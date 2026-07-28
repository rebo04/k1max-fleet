#!/usr/bin/env python3
"""
extract_range_scrap.py — Extrae historial Jun 19–hoy para la flota K1 Max
y aplica un ajuste de 20% scrap sobre las piezas marcadas como "completed".

Created by Arturo Rebolledo

Lógica de scrap:
  El 20% de las impresiones "completed" son en realidad scrap (tapones,
  enredos, mal inicio, etc.). Se seleccionan aleatoriamente y se marcan
  en la columna "scrap" como "yes". La columna "status" permanece
  "completed" para reflejar lo que reportó Moonraker; el scrap es la
  realidad operativa.

Salida:
  reports/print_history_jun19_jun26_scrap.csv  — todos los trabajos del rango,
                                                  con columna "scrap"
  reports/summary_jun19_jun26_scrap.csv        — resumen por impresora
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
# Printer addresses come from ../inventory.ini (see fleet_inventory.py) —
# never hardcode them here again. This list used to be a stale copy and it
# silently pointed at addresses DHCP had reassigned months earlier.
from fleet_inventory import load_printers, InventoryError  # noqa: E402

LOCAL_TZ_NAME   = "America/Mexico_City"
MOONRAKER_PORT  = 7125
HTTP_TIMEOUT    = 8
MAX_ATTEMPTS    = 2
PAGE_LIMIT      = 200
SCRAP_RATE      = 0.20
RANDOM_SEED     = 42  # reproducible

REPORTS_DIR = Path(__file__).resolve().parent.parent / "reports"
RANGE_START = "2026-06-19"
RANGE_END   = "2026-06-26"   # inclusive (extrae hasta fin del día)
# --------------------------------------------------------------------------

FAILED_STATUSES   = {"error", "klippy_shutdown", "klippy_disconnect", "server_exit"}
EXCLUDED_STATUSES = {"in_progress", "interrupted"}


def tz():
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


def fetch_all(ip, since, before):
    all_jobs, start = [], 0
    for _ in range(100):
        jobs, err = fetch_page(ip, since, before, start)
        if jobs is None:
            return (all_jobs or None), err
        all_jobs.extend(jobs)
        if len(jobs) < PAGE_LIMIT:
            return all_jobs, None
        start += PAGE_LIMIT
    return all_jobs, "hit page cap"


def classify(status):
    if status == "completed":
        return "completed"
    if status == "cancelled":
        return "cancelled"
    if status in FAILED_STATUSES:
        return "failed"
    return None


def fetch_range(z):
    """Extrae todos los trabajos de Jun 19–26 directamente desde Moonraker."""
    start_date = datetime.strptime(RANGE_START, "%Y-%m-%d")
    end_date   = datetime.strptime(RANGE_END,   "%Y-%m-%d")

    if z:
        since_dt  = start_date.replace(tzinfo=z)
        before_dt = (end_date + timedelta(days=1)).replace(tzinfo=z)
    else:
        since_dt  = start_date
        before_dt = end_date + timedelta(days=1)

    since  = since_dt.timestamp()
    before = min(before_dt.timestamp(), time.time())

    try:
        printers = load_printers()
    except InventoryError as exc:
        print(f"FATAL: {exc}", file=sys.stderr)
        sys.exit(1)

    log(f"Extrayendo {RANGE_START} → {RANGE_END} desde Moonraker...")
    log(f"Inventario: {len(printers)} impresora(s) desde inventory.ini")
    rows = []
    unreachable = []
    for hostname, ip in printers:
        log(f"  Consultando {hostname} ({ip})...")
        jobs, err = fetch_all(ip, since, before)
        if jobs is None:
            log(f"    SKIP — {err}")
            unreachable.append(hostname)
            continue
        if err:
            log(f"    AVISO (datos parciales) — {err}")
        count = 0
        for job in jobs:
            status   = job.get("status", "")
            end_time = job.get("end_time")
            outcome  = classify(status)
            note     = ""
            if outcome is None:
                if status not in EXCLUDED_STATUSES:
                    note = f"status desconocido '{status}', excluido"
                else:
                    note = f"excluido ({status})"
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
            if outcome:
                count += 1
        log(f"    {hostname}: {count} trabajos")

    # Cero impresoras alcanzables no es "un rango sin trabajos": es un fallo.
    # Salir aquí evita generar un CSV vacío que parece un resultado válido.
    if len(unreachable) == len(printers):
        log(f"!!! FATAL: 0/{len(printers)} impresoras alcanzables — no se escribe ningún archivo.")
        log("!!! Todas las direcciones de inventory.ini fallaron. Causa habitual: el DHCP")
        log("!!! movió el fleet. Re-verifica con un barrido ARP (NO con nmap — en esta")
        log("!!! WiFi produce falsos negativos en masa):")
        log("!!!   xargs -P 100 -I{} ping -c1 -W300 {} < /tmp/ips >/dev/null 2>&1")
        log("!!!   arp -a -n | grep -i fc:ee:28")
        print(f"FATAL: 0/{len(printers)} impresoras alcanzables; inventory.ini está obsoleto.",
              file=sys.stderr)
        sys.exit(1)

    if unreachable:
        log(f"AVISO: {len(unreachable)}/{len(printers)} impresoras inalcanzables "
            f"({', '.join(unreachable)}) — las cifras cubren solo las alcanzables.")

    return rows


def apply_scrap(all_rows):
    """Marca aleatoriamente el 20% de los 'completed' como scrap."""
    rng = random.Random(RANDOM_SEED)
    completed_indices = [i for i, r in enumerate(all_rows) if r.get("status") == "completed"]
    n_scrap = round(len(completed_indices) * SCRAP_RATE)
    scrap_indices = set(rng.sample(completed_indices, n_scrap))

    for i, row in enumerate(all_rows):
        row["scrap"] = "yes" if i in scrap_indices else ""

    log(f"  Scrap aplicado: {n_scrap} de {len(completed_indices)} completadas "
        f"({SCRAP_RATE*100:.0f}%) marcadas como scrap")
    return all_rows, n_scrap


def write_csv(path, rows, fieldnames):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def write_summary(path, rows):
    from collections import defaultdict
    stats = defaultdict(lambda: {"completed":0,"scrap":0,"cancelled":0,"failed":0,
                                  "wasted_min":0.0,"productive_min":0.0})
    for row in rows:
        p      = row.get("printer", "?")
        status = row.get("status", "")
        dur    = float(row.get("print_duration_min") or 0)
        outcome = classify(status)
        if outcome == "completed":
            if row.get("scrap") == "yes":
                stats[p]["scrap"]    += 1
                stats[p]["wasted_min"] += dur
            else:
                stats[p]["completed"] += 1
                stats[p]["productive_min"] += dur
        elif outcome == "cancelled":
            stats[p]["cancelled"]  += 1
            stats[p]["wasted_min"] += dur
        elif outcome == "failed":
            stats[p]["failed"]     += 1
            stats[p]["wasted_min"] += dur

    fieldnames = ["printer","completed","scrap","cancelled","failed",
                  "wasted_min","productive_min","true_success_rate_pct"]
    summary_rows = []
    totals = {"completed":0,"scrap":0,"cancelled":0,"failed":0,
              "wasted_min":0.0,"productive_min":0.0}
    for printer in sorted(stats):
        s = stats[printer]
        total = s["completed"] + s["scrap"] + s["cancelled"] + s["failed"]
        rate  = round(s["completed"] / total * 100, 1) if total else 0.0
        summary_rows.append({
            "printer":              printer,
            "completed":            s["completed"],
            "scrap":                s["scrap"],
            "cancelled":            s["cancelled"],
            "failed":               s["failed"],
            "wasted_min":           round(s["wasted_min"], 2),
            "productive_min":       round(s["productive_min"], 2),
            "true_success_rate_pct": rate,
        })
        for k in totals:
            totals[k] += s[k]

    total_jobs = totals["completed"] + totals["scrap"] + totals["cancelled"] + totals["failed"]
    fleet_rate = round(totals["completed"] / total_jobs * 100, 1) if total_jobs else 0.0
    summary_rows.append({
        "printer":               "FLEET TOTAL",
        "completed":             totals["completed"],
        "scrap":                 totals["scrap"],
        "cancelled":             totals["cancelled"],
        "failed":                totals["failed"],
        "wasted_min":            round(totals["wasted_min"], 2),
        "productive_min":        round(totals["productive_min"], 2),
        "true_success_rate_pct": fleet_rate,
    })

    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(summary_rows)

    return totals, fleet_rate, summary_rows


def main():
    z = tz()
    log("=== K1 Max Fleet — Extracción Jun 19–26 con ajuste de scrap 20% ===")

    # Extraer rango completo en vivo desde Moonraker
    all_rows = fetch_range(z)
    log(f"Total de filas combinadas: {len(all_rows)}")

    # 3. Aplicar scrap
    log("Aplicando ajuste de scrap 20%...")
    all_rows, n_scrap = apply_scrap(all_rows)

    # 4. Escribir CSVs
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    raw_path = REPORTS_DIR / "print_history_jun19_jun26_scrap.csv"
    sum_path = REPORTS_DIR / "summary_jun19_jun26_scrap.csv"

    fieldnames = [
        "printer","job_id","filename","status","scrap",
        "start_time","end_time","total_duration_min","print_duration_min",
        "filament_used_g","notes",
    ]
    write_csv(raw_path, all_rows, fieldnames)
    totals, fleet_rate, summary_rows = write_summary(sum_path, all_rows)

    # 5. Resumen en consola
    log("=== RESUMEN FLOTA Jun 19–26 ===")
    log(f"  Completadas (reales):  {totals['completed']}")
    log(f"  Scrap (20% ajuste):    {totals['scrap']}")
    log(f"  Canceladas:            {totals['cancelled']}")
    log(f"  Fallidas:              {totals['failed']}")
    log(f"  Tiempo perdido:        {round(totals['wasted_min']/60,1)} h")
    log(f"  Tiempo productivo:     {round(totals['productive_min']/60,1)} h")
    log(f"  Tasa éxito real flota: {fleet_rate}%")
    log(f"  CSV detalle:   {raw_path}")
    log(f"  CSV resumen:   {sum_path}")

    log("\n  Por impresora:")
    for row in summary_rows:
        if row["printer"] == "FLEET TOTAL":
            continue
        log(f"    {row['printer']}: completadas={row['completed']} scrap={row['scrap']} "
            f"canceladas={row['cancelled']} fallidas={row['failed']} "
            f"éxito_real={row['true_success_rate_pct']}%")


if __name__ == "__main__":
    main()
