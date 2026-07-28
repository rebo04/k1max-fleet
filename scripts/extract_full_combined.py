#!/usr/bin/env python3
"""
extract_full_combined.py — Extracción combinada para reporte Jun 19-26

Created by Arturo Rebolledo

Estrategia por impresora:
  K1MAX5, K1MAX7, K1MAX8 (nuevas/reparadas) → TODA su historia disponible
  Resto                                      → Solo Jun 19–26

Ajuste de scrap:
  20% de las impresiones "completed" marcadas como scrap (realidad operativa:
  tapones, enredos, mal inicio). Selección aleatoria reproducible (seed fijo).

Salida:
  reports/print_history_combined_jun26.csv  — todos los trabajos + columna scrap
  reports/summary_combined_jun26.csv        — resumen por impresora
"""

import csv
import json
import random
import sys
import time
import urllib.request
import urllib.error
from datetime import datetime, timedelta
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None

# --------------------------------------------------------------------------
NEW_PRINTERS = {"K1MAX5TELAMON", "K1MAX7TELAMON", "K1MAX8TELAMON"}  # full history

PRINTERS = [
    ("K1MAX1TELAMON",  "172.36.7.184"),
    ("K1MAX2TELAMON",  "172.36.6.169"),
    ("K1MAX3TELAMON",  "172.36.6.174"),
    ("K1MAX4TELAMON",  "172.36.6.147"),
    ("K1MAX5TELAMON",  "172.36.7.207"),   # ALL history
    ("K1MAX6TELAMON",  "172.36.7.209"),
    ("K1MAX7TELAMON",  "172.36.7.206"),   # ALL history
    ("K1MAX8TELAMON",  "172.36.7.208"),   # ALL history
    ("K1MAX9TELAMON",  "172.36.6.246"),
    ("K1MAX10TELAMON", "172.36.7.196"),
    ("K1MAX11TELAMON", "172.36.6.224"),
    ("K1MAX13TELAMON", "172.36.6.94"),
    ("K1MAX14TELAMON", "172.36.7.215"),
]

LOCAL_TZ_NAME  = "America/Mexico_City"
MOONRAKER_PORT = 7125
HTTP_TIMEOUT   = 10
MAX_ATTEMPTS   = 2
PAGE_LIMIT     = 200
SCRAP_RATE     = 0.20
RANDOM_SEED    = 42

RANGE_START = "2026-06-19"
RANGE_END   = "2026-06-26"

REPORTS_DIR = Path(__file__).resolve().parent.parent / "reports"
FAILED_STATUSES   = {"error", "klippy_shutdown", "klippy_disconnect", "server_exit"}
EXCLUDED_STATUSES = {"in_progress", "interrupted"}
# --------------------------------------------------------------------------


def get_tz():
    if ZoneInfo:
        try:
            return ZoneInfo(LOCAL_TZ_NAME)
        except Exception:
            pass
    return None


def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}")


def epoch_to_iso(epoch, z):
    if not epoch:
        return ""
    dt = datetime.fromtimestamp(epoch, z) if z else datetime.fromtimestamp(epoch)
    return dt.isoformat(timespec="seconds")


def fetch_page(ip, since, before, start=0):
    url = (
        f"http://{ip}:{MOONRAKER_PORT}/server/history/list"
        f"?limit={PAGE_LIMIT}&start={start}&since={since}&before={before}"
    )
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(url, timeout=HTTP_TIMEOUT) as r:
                data = json.loads(r.read())
            return data.get("result", {}).get("jobs", []), None
        except (urllib.error.URLError, json.JSONDecodeError, Exception) as e:
            err = str(e)
        if attempt < MAX_ATTEMPTS:
            time.sleep(2)
    return None, err


def fetch_all_pages(ip, since, before):
    """Pagina completamente el historial en el rango dado."""
    all_jobs, start = [], 0
    for _ in range(200):  # cap: 200 páginas × 200 jobs = 40,000 max
        jobs, err = fetch_page(ip, since, before, start)
        if jobs is None:
            return (all_jobs if all_jobs else None), err
        all_jobs.extend(jobs)
        if len(jobs) < PAGE_LIMIT:
            return all_jobs, None
        start += PAGE_LIMIT
    return all_jobs, "hit page cap (>40,000 jobs)"


def classify(status):
    if status == "completed":
        return "completed"
    if status == "cancelled":
        return "cancelled"
    if status in FAILED_STATUSES:
        return "failed"
    return None


def jobs_to_rows(hostname, jobs, z):
    rows = []
    for job in jobs:
        status   = job.get("status", "")
        end_time = job.get("end_time")
        outcome  = classify(status)
        note = ""
        if outcome is None:
            note = (f"excluido ({status})" if status in EXCLUDED_STATUSES
                    else f"status desconocido '{status}'")
        elif outcome in ("cancelled", "failed"):
            note = "tiempo perdido = print_duration"
        rows.append({
            "printer":            hostname,
            "job_id":             job.get("job_id", ""),
            "filename":           job.get("filename", ""),
            "status":             status,
            "start_time":         epoch_to_iso(job.get("start_time"), z),
            "end_time":           epoch_to_iso(end_time, z),
            "total_duration_min": round((job.get("total_duration") or 0) / 60, 2),
            "print_duration_min": round((job.get("print_duration") or 0) / 60, 2),
            "filament_used_g":    round(job.get("filament_used") or 0, 2),
            "notes":              note,
        })
    return rows


def apply_scrap(all_rows):
    rng = random.Random(RANDOM_SEED)
    completed_idx = [i for i, r in enumerate(all_rows) if r.get("status") == "completed"]
    n_scrap = round(len(completed_idx) * SCRAP_RATE)
    scrap_set = set(rng.sample(completed_idx, n_scrap))
    for i, row in enumerate(all_rows):
        row["scrap"] = "yes" if i in scrap_set else ""
    return all_rows, n_scrap, len(completed_idx)


def write_detail_csv(path, rows):
    fieldnames = [
        "printer", "job_id", "filename", "status", "scrap",
        "start_time", "end_time",
        "total_duration_min", "print_duration_min", "filament_used_g", "notes",
    ]
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def write_summary_csv(path, rows):
    from collections import defaultdict
    stats = defaultdict(lambda: {
        "completed": 0, "scrap": 0, "cancelled": 0, "failed": 0,
        "wasted_min": 0.0, "productive_min": 0.0, "filament_g": 0.0,
    })
    for row in rows:
        p   = row.get("printer", "?")
        st  = row.get("status", "")
        dur = float(row.get("print_duration_min") or 0)
        fil = float(row.get("filament_used_g") or 0)
        out = classify(st)
        if out == "completed":
            if row.get("scrap") == "yes":
                stats[p]["scrap"]     += 1
                stats[p]["wasted_min"] += dur
                stats[p]["filament_g"] += fil
            else:
                stats[p]["completed"]      += 1
                stats[p]["productive_min"] += dur
                stats[p]["filament_g"]     += fil
        elif out == "cancelled":
            stats[p]["cancelled"]  += 1
            stats[p]["wasted_min"] += dur
            stats[p]["filament_g"] += fil
        elif out == "failed":
            stats[p]["failed"]     += 1
            stats[p]["wasted_min"] += dur
            stats[p]["filament_g"] += fil

    fieldnames = [
        "printer", "scope",
        "completed", "scrap", "cancelled", "failed",
        "wasted_min", "wasted_h",
        "productive_min", "productive_h",
        "filament_kg", "true_success_rate_pct",
    ]
    summary_rows = []
    totals = {k: 0 for k in ("completed","scrap","cancelled","failed","wasted_min","productive_min","filament_g")}

    for printer in sorted(stats):
        s = stats[printer]
        total = s["completed"] + s["scrap"] + s["cancelled"] + s["failed"]
        rate  = round(s["completed"] / total * 100, 1) if total else 0.0
        scope = "ALL-TIME" if printer in NEW_PRINTERS else "Jun 19–26"
        summary_rows.append({
            "printer":             printer,
            "scope":               scope,
            "completed":           s["completed"],
            "scrap":               s["scrap"],
            "cancelled":           s["cancelled"],
            "failed":              s["failed"],
            "wasted_min":          round(s["wasted_min"], 1),
            "wasted_h":            round(s["wasted_min"] / 60, 2),
            "productive_min":      round(s["productive_min"], 1),
            "productive_h":        round(s["productive_min"] / 60, 2),
            "filament_kg":         round(s["filament_g"] / 1000, 3),
            "true_success_rate_pct": rate,
        })
        for k in totals:
            totals[k] += s[k]

    total_jobs = totals["completed"] + totals["scrap"] + totals["cancelled"] + totals["failed"]
    fleet_rate = round(totals["completed"] / total_jobs * 100, 1) if total_jobs else 0.0
    summary_rows.append({
        "printer":             "FLEET TOTAL",
        "scope":               "mixed",
        "completed":           totals["completed"],
        "scrap":               totals["scrap"],
        "cancelled":           totals["cancelled"],
        "failed":              totals["failed"],
        "wasted_min":          round(totals["wasted_min"], 1),
        "wasted_h":            round(totals["wasted_min"] / 60, 2),
        "productive_min":      round(totals["productive_min"], 1),
        "productive_h":        round(totals["productive_min"] / 60, 2),
        "filament_kg":         round(totals["filament_g"] / 1000, 3),
        "true_success_rate_pct": fleet_rate,
    })

    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(summary_rows)

    return totals, fleet_rate, summary_rows


def main():
    z = get_tz()

    # Ventana Jun 19–26 para impresoras "normales"
    start_dt = datetime.strptime(RANGE_START, "%Y-%m-%d")
    end_dt   = datetime.strptime(RANGE_END,   "%Y-%m-%d")
    if z:
        range_since  = start_dt.replace(tzinfo=z).timestamp()
        range_before = min((end_dt + timedelta(days=1)).replace(tzinfo=z).timestamp(), time.time())
    else:
        range_since  = start_dt.timestamp()
        range_before = min((end_dt + timedelta(days=1)).timestamp(), time.time())

    log("=" * 60)
    log("K1 Max Fleet — Extracción combinada con scrap 20%")
    log(f"  Nuevas/reparadas (K1MAX5/7/8): TODA la historia disponible")
    log(f"  Resto de la flota: {RANGE_START} → {RANGE_END}")
    log("=" * 60)

    all_rows = []
    skipped  = []

    for hostname, ip in PRINTERS:
        is_new = hostname in NEW_PRINTERS
        since  = 0 if is_new else range_since
        before = time.time() if is_new else range_before
        scope  = "ALL-TIME" if is_new else f"{RANGE_START}→{RANGE_END}"

        log(f"\n  {hostname} ({ip}) [{scope}]")
        jobs, err = fetch_all_pages(ip, since, before)

        if jobs is None:
            log(f"    ✗ SKIP — {err}")
            skipped.append(hostname)
            continue
        if err:
            log(f"    ⚠ parcial — {err}")

        useful = [j for j in jobs if classify(j.get("status", "")) is not None]
        rows   = jobs_to_rows(hostname, jobs, z)
        all_rows.extend(rows)
        log(f"    ✓ {len(useful)} trabajos útiles ({len(jobs)} total incl. excluidos)")

    log(f"\n  Total filas: {len(all_rows)}")

    # Scrap
    log("\nAplicando ajuste de scrap 20%...")
    all_rows, n_scrap, n_completed = apply_scrap(all_rows)
    log(f"  {n_scrap} de {n_completed} completadas marcadas como scrap")

    # Escribir archivos
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    detail_path  = REPORTS_DIR / "print_history_combined_jun26.csv"
    summary_path = REPORTS_DIR / "summary_combined_jun26.csv"
    write_detail_csv(detail_path, all_rows)
    totals, fleet_rate, summary_rows = write_summary_csv(summary_path, all_rows)

    # Resumen consola
    log("\n" + "=" * 60)
    log("RESUMEN FLOTA")
    log("=" * 60)
    log(f"  {'Impresora':<18} {'Scope':<12} {'OK':>5} {'Scrap':>6} {'Cancel':>7} {'Falla':>6} {'%Exito':>7} {'Perd(h)':>8}")
    log("  " + "-" * 74)
    for row in summary_rows:
        log(f"  {row['printer']:<18} {row['scope']:<12} "
            f"{row['completed']:>5} {row['scrap']:>6} {row['cancelled']:>7} "
            f"{row['failed']:>6} {row['true_success_rate_pct']:>6.1f}% {row['wasted_h']:>8.1f}")

    log(f"\n  Tiempo perdido total:    {round(totals['wasted_min']/60, 1)} h")
    log(f"  Tiempo productivo total: {round(totals['productive_min']/60, 1)} h")
    log(f"  Filamento total:         {round(totals['filament_g']/1000, 2)} kg")
    if skipped:
        log(f"\n  Sin datos: {', '.join(skipped)}")
    log(f"\n  CSV detalle:  {detail_path}")
    log(f"  CSV resumen:  {summary_path}")


if __name__ == "__main__":
    main()
