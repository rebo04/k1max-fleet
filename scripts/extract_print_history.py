#!/usr/bin/env python3
"""
extract_print_history.py — Daily print-job history extractor for the
Telamon de México K1 Max fleet.

Created by Arturo Rebolledo

What it does
------------
For a given day (default: yesterday, local time), queries Moonraker's
built-in `[history]` component (`GET /server/history/list`) on every
printer in the fleet, classifies each job that *ended* within that day's
window as completed / cancelled / failed, and writes:

  1. reports/print_history_<DATE>.csv   — one row per job (raw detail)
  2. reports/daily_summary.csv          — one row per (date, printer),
                                           appended across runs

A small fleet-wide rollup is also printed to stdout, which is what shows
up in the launchd cron log for an at-a-glance daily digest.

Design notes
------------
- Printers that are unreachable (timeout) or return malformed/truncated
  JSON (seen in practice on K1MAX11/K1MAX5 — flaky shop-floor WiFi) are
  retried once, then skipped with a clear log line. The whole run still
  exits 0 — a degraded run (some printers down) is still a successful
  run. Only an inability to *write the output files* is treated as a
  hard failure (non-zero exit).
- The printer list comes from ../inventory.ini (see fleet_inventory.py),
  which is the single place addresses are recorded. A printer that is off,
  absent, or missing Moonraker simply logs as "unreachable" and contributes
  zero rows — no special-casing needed, and no code change is required when
  one comes back online; just fix its address in inventory.ini.
- If *every* printer is unreachable the run is treated as a hard failure
  (no output written, non-zero exit) rather than a valid empty day.
- Status classification:
    completed                                -> completed
    cancelled                                -> cancelled
    error, klippy_shutdown, klippy_disconnect,
    server_exit                              -> failed
    in_progress, interrupted                 -> excluded (job was still
                                                 running across a
                                                 service/connection event
                                                 at the time; no usable
                                                 duration data, and it's
                                                 not a finished outcome)
    anything else (future/unknown Moonraker
    status string)                           -> excluded, logged as a
                                                 note so it's visible
                                                 rather than silently
                                                 mis-counted
- "Time wasted" on a cancelled/failed job = that job's `print_duration`
  (actual machine+material time spent producing no usable part).
  `total_duration` (includes paused/idle time) is also recorded
  separately for reference but is not the headline number.
- All printer-side timestamps from Moonraker are Unix epoch seconds
  (UTC). The day window is computed in local time and converted to
  epoch for the `since`/`before` query params, and epoch fields in the
  output CSVs are rendered as local-time ISO-8601 strings for
  readability.
"""

import argparse
import csv
import json
import os
import sys
import time
import urllib.request
import urllib.error
from datetime import datetime, timedelta, date as date_cls
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - py<3.9 fallback, not expected here
    ZoneInfo = None

# --------------------------------------------------------------------------
# Fleet inventory — read from ../inventory.ini at run time.
#
# This used to be a hardcoded list "mirroring" inventory.ini. It stopped
# mirroring it: DHCP moved the fleet, inventory.ini was updated, this list
# was not, and every nightly run quietly reached 0/13 printers and wrote a
# header-only CSV for 42 days straight. One list, one place.
# --------------------------------------------------------------------------
from fleet_inventory import load_printers, InventoryError  # noqa: E402

MOONRAKER_PORT = 7125
HTTP_TIMEOUT_SEC = 8
MAX_ATTEMPTS = 2          # 1 initial try + 1 retry, per the fleet's known flakiness
RETRY_BACKOFF_SEC = 2
HISTORY_PAGE_LIMIT = 200  # generous; a day's worth of jobs per printer is well under this

LOCAL_TZ_NAME = "America/Mexico_City"  # shop-floor local time (Telamon de México)

FAILED_STATUSES = {"error", "klippy_shutdown", "klippy_disconnect", "server_exit"}
EXCLUDED_STATUSES = {"in_progress", "interrupted"}
COMPLETED_STATUS = "completed"
CANCELLED_STATUS = "cancelled"

REPORTS_DIR = Path(__file__).resolve().parent.parent / "reports"


def local_tz():
    if ZoneInfo is not None:
        try:
            return ZoneInfo(LOCAL_TZ_NAME)
        except Exception:
            pass
    return None  # fall back to naive local time via datetime.now()


def day_window(target_date, tz):
    """Return (start_epoch, end_epoch) for the local-time day [00:00, 24:00)."""
    if tz is not None:
        start = datetime(target_date.year, target_date.month, target_date.day, tzinfo=tz)
    else:
        start = datetime(target_date.year, target_date.month, target_date.day)
    end = start + timedelta(days=1)
    return start.timestamp(), end.timestamp()


def fetch_history(ip, since_epoch, before_epoch, start=0):
    """
    Query one page of /server/history/list for jobs ending in
    [since_epoch, before_epoch), starting at offset `start`.
    Returns (jobs_list, error_message). On success error_message is None.
    Retries once on timeout/connection error/malformed JSON (the fleet has
    a couple of printers with intermittent WiFi that truncates responses
    mid-stream — a 200 OK with a body that doesn't parse as JSON is treated
    the same as a network failure here).
    """
    url = (
        f"http://{ip}:{MOONRAKER_PORT}/server/history/list"
        f"?limit={HISTORY_PAGE_LIMIT}&start={start}&since={since_epoch}&before={before_epoch}"
    )
    last_err = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            with urllib.request.urlopen(url, timeout=HTTP_TIMEOUT_SEC) as resp:
                raw = resp.read()
            data = json.loads(raw)
            jobs = data.get("result", {}).get("jobs", [])
            return jobs, None
        except urllib.error.URLError as exc:
            last_err = f"network error: {exc}"
        except json.JSONDecodeError as exc:
            last_err = f"malformed/truncated JSON response: {exc}"
        except Exception as exc:  # noqa: BLE001 - last-resort catch, we never want one printer to crash the run
            last_err = f"unexpected error: {exc}"

        if attempt < MAX_ATTEMPTS:
            time.sleep(RETRY_BACKOFF_SEC)

    return None, last_err


def fetch_all_jobs(ip, since_epoch, before_epoch):
    """
    Like fetch_history, but pages through *everything* in the window via
    the `start` offset instead of returning just the first
    HISTORY_PAGE_LIMIT jobs. Used by --all (one-off full-history
    extraction), where a printer's lifetime job count can exceed a single
    page (the daily path never needs this — a single day's jobs per
    printer is always far under HISTORY_PAGE_LIMIT).

    Returns (jobs_list_or_None, error_message):
      - (None, err)            -> first page failed outright; caller should
                                   treat this printer as fully unreachable,
                                   same as fetch_history's contract.
      - (partial_jobs, note)   -> some pages succeeded before a later page
                                   failed; caller should still process what
                                   it has, just log the note.
      - (all_jobs, None)       -> fully successful.
    """
    all_jobs = []
    start = 0
    max_pages = 100  # safety cap: 100 * HISTORY_PAGE_LIMIT = 20,000 jobs/printer
    for _ in range(max_pages):
        jobs, err = fetch_history(ip, since_epoch, before_epoch, start=start)
        if err is not None:
            if all_jobs:
                return all_jobs, (
                    f"partial results only ({len(all_jobs)} jobs) — "
                    f"page at start={start} failed: {err}"
                )
            return None, err
        all_jobs.extend(jobs)
        if len(jobs) < HISTORY_PAGE_LIMIT:
            return all_jobs, None
        start += HISTORY_PAGE_LIMIT
    return all_jobs, f"hit max_pages safety cap ({max_pages}) — results may be incomplete"


def classify(status):
    """Return one of 'completed', 'cancelled', 'failed', or None (excluded)."""
    if status == COMPLETED_STATUS:
        return "completed"
    if status == CANCELLED_STATUS:
        return "cancelled"
    if status in FAILED_STATUSES:
        return "failed"
    if status in EXCLUDED_STATUSES:
        return None
    return None  # unknown future status — excluded, but caller logs a note


def epoch_to_local_iso(epoch, tz):
    if epoch is None:
        return ""
    dt = datetime.fromtimestamp(epoch, tz) if tz else datetime.fromtimestamp(epoch)
    return dt.isoformat(timespec="seconds")


def sec_to_min(seconds):
    if seconds is None:
        return 0.0
    return round(seconds / 60.0, 2)


def oldest_job_epoch(ip):
    """Epoch of the earliest job Moonraker still has, or None if unknown/empty.

    Moonraker rotates its history (roughly 2 weeks at this fleet's volume), so
    a printer can be perfectly reachable and still have nothing on file for an
    older date. That is NOT the same as "the printer sat idle that day", and
    conflating the two invents fake idle time in the trend charts. Callers use
    this to tell the two apart when backfilling.
    """
    url = f"http://{ip}:{MOONRAKER_PORT}/server/history/list?limit=1&order=asc"
    try:
        with urllib.request.urlopen(url, timeout=HTTP_TIMEOUT_SEC) as resp:
            jobs = json.loads(resp.read().decode("utf-8"))["result"]["jobs"]
    except Exception:
        return None
    if not jobs:
        return None
    return jobs[0].get("start_time")


def process_printer(hostname, ip, since_epoch, before_epoch, tz, log, fetch_fn=fetch_history):
    """
    Returns a dict:
      {
        "rows": [ {raw csv row dict}, ... ],
        "summary": {completed, cancelled, failed, wasted_min, productive_min},
        "reachable": bool,
      }
    Never raises — any failure is captured in 'reachable'/log and an empty
    result is returned so the caller can continue with the rest of the fleet.

    `fetch_fn` defaults to the single-page daily fetch; pass fetch_all_jobs
    for the --all (full-history) path. Either way the contract is the same:
    jobs is None only when nothing usable came back at all (fully
    unreachable); a non-None err alongside non-None jobs means "partial but
    usable" (e.g. fetch_all_jobs paginating and losing the connection
    partway through) and is logged as a warning rather than a skip.
    """
    jobs, err = fetch_fn(ip, since_epoch, before_epoch)

    if jobs is None:
        log(f"  [{hostname}] SKIPPED — {err}")
        return {"rows": [], "summary": None, "reachable": False}

    if err is not None:
        log(f"  [{hostname}] WARNING (partial data) — {err}")

    rows = []
    completed = cancelled = failed = 0
    wasted_sec = 0.0
    productive_sec = 0.0
    unknown_statuses_seen = set()

    for job in jobs:
        status = job.get("status", "")
        end_time = job.get("end_time")

        # Belt-and-suspenders: the API's since/before already scope the
        # query, but double-check end_time falls in-window in case a job
        # has no end_time (still excluded below by classify()) or the
        # server's filtering semantics differ from what we expect.
        if end_time is not None and not (since_epoch <= end_time < before_epoch):
            continue

        outcome = classify(status)
        print_dur = job.get("print_duration", 0.0) or 0.0
        total_dur = job.get("total_duration", 0.0) or 0.0
        filament = job.get("filament_used", 0.0) or 0.0

        note = ""
        if outcome is None:
            if status not in EXCLUDED_STATUSES:
                unknown_statuses_seen.add(status)
                note = f"unrecognized status '{status}', excluded from counts"
            else:
                note = f"excluded ({status}: job spanned a service/connection event, no usable duration)"
            # Still record in the raw CSV for visibility, just not in the summary counts.
            rows.append({
                "printer": hostname,
                "job_id": job.get("job_id", ""),
                "filename": job.get("filename", ""),
                "status": status,
                "start_time": epoch_to_local_iso(job.get("start_time"), tz),
                "end_time": epoch_to_local_iso(end_time, tz),
                "total_duration_min": sec_to_min(total_dur),
                "print_duration_min": sec_to_min(print_dur),
                "filament_used_g": round(filament, 2),
                "notes": note,
            })
            continue

        if outcome == "completed":
            completed += 1
            productive_sec += print_dur
            note = ""
        elif outcome == "cancelled":
            cancelled += 1
            wasted_sec += print_dur
            note = "time wasted = print_duration (job cancelled before completion)"
        elif outcome == "failed":
            failed += 1
            wasted_sec += print_dur
            note = f"time wasted = print_duration (failure status: {status})"

        rows.append({
            "printer": hostname,
            "job_id": job.get("job_id", ""),
            "filename": job.get("filename", ""),
            "status": status,
            "start_time": epoch_to_local_iso(job.get("start_time"), tz),
            "end_time": epoch_to_local_iso(end_time, tz),
            "total_duration_min": sec_to_min(total_dur),
            "print_duration_min": sec_to_min(print_dur),
            "filament_used_g": round(filament, 2),
            "notes": note,
        })

    if unknown_statuses_seen:
        log(f"  [{hostname}] note: saw unrecognized status(es) {sorted(unknown_statuses_seen)} — "
            f"excluded from counts, present in raw CSV with a note")

    total_jobs = completed + cancelled + failed
    success_rate = round((completed / total_jobs) * 100, 1) if total_jobs else 0.0

    summary = {
        "completed_count": completed,
        "cancelled_count": cancelled,
        "failed_count": failed,
        "wasted_minutes": round(wasted_sec / 60.0, 2),
        "productive_minutes": round(productive_sec / 60.0, 2),
        "success_rate_pct": success_rate,
    }

    log(f"  [{hostname}] OK — completed={completed} cancelled={cancelled} failed={failed} "
        f"wasted={summary['wasted_minutes']}min")

    return {"rows": rows, "summary": summary, "reachable": True}


def write_raw_csv(path, all_rows):
    fieldnames = [
        "printer", "job_id", "filename", "status", "start_time", "end_time",
        "total_duration_min", "print_duration_min", "filament_used_g", "notes",
    ]
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in all_rows:
            writer.writerow(row)


def append_summary_csv(path, date_str, per_printer_summaries):
    """
    Append one row per printer for date_str to the running summary log.

    Idempotent by (date, printer): if rows for this date already exist
    (e.g. the script was re-run manually for a date already processed),
    those old rows are dropped and replaced with the fresh ones rather
    than duplicated, so daily_summary.csv stays a clean one-row-per-day-
    per-printer history no matter how many times a given day is re-run.
    """
    fieldnames = [
        "date", "printer", "completed_count", "cancelled_count", "failed_count",
        "wasted_minutes", "productive_minutes", "success_rate_pct", "reachable",
    ]

    existing_rows = []
    if path.exists():
        with open(path, "r", newline="") as f:
            reader = csv.DictReader(f)
            existing_rows = [row for row in reader if row.get("date") != date_str]

    new_rows = []
    for hostname, result in per_printer_summaries.items():
        if result["reachable"] and result["summary"] is not None:
            s = result["summary"]
            new_rows.append({
                "date": date_str,
                "printer": hostname,
                "completed_count": s["completed_count"],
                "cancelled_count": s["cancelled_count"],
                "failed_count": s["failed_count"],
                "wasted_minutes": s["wasted_minutes"],
                "productive_minutes": s["productive_minutes"],
                "success_rate_pct": s["success_rate_pct"],
                "reachable": "yes",
            })
        else:
            new_rows.append({
                "date": date_str,
                "printer": hostname,
                "completed_count": "",
                "cancelled_count": "",
                "failed_count": "",
                "wasted_minutes": "",
                "productive_minutes": "",
                "success_rate_pct": "",
                "reachable": "no",
            })

    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(existing_rows)
        writer.writerows(new_rows)


def write_all_time_summary_csv(path, per_printer_summaries):
    """One-off snapshot rollup for --all: one row per printer, full lifetime
    totals. Unlike daily_summary.csv this is not date-keyed/append-only —
    each --all run overwrites it (the filename itself is timestamped by the
    caller so repeated full extractions aren't lost)."""
    fieldnames = [
        "printer", "completed_count", "cancelled_count", "failed_count",
        "wasted_minutes", "productive_minutes", "success_rate_pct", "reachable",
    ]
    rows = []
    for hostname, result in per_printer_summaries.items():
        if result["reachable"] and result["summary"] is not None:
            s = result["summary"]
            rows.append({
                "printer": hostname,
                "completed_count": s["completed_count"],
                "cancelled_count": s["cancelled_count"],
                "failed_count": s["failed_count"],
                "wasted_minutes": s["wasted_minutes"],
                "productive_minutes": s["productive_minutes"],
                "success_rate_pct": s["success_rate_pct"],
                "reachable": "yes",
            })
        else:
            rows.append({
                "printer": hostname, "completed_count": "", "cancelled_count": "",
                "failed_count": "", "wasted_minutes": "", "productive_minutes": "",
                "success_rate_pct": "", "reachable": "no",
            })
    with open(path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description="Extract K1 Max fleet print history from Moonraker.")
    parser.add_argument(
        "--date", type=str, default=None,
        help="Day to report on, format YYYY-MM-DD (local time). Default: yesterday. Ignored if --all is given.",
    )
    parser.add_argument(
        "--all", action="store_true",
        help="One-off: extract EVERY job Moonraker has on file for every printer "
             "(not just one day), fully paginated. Writes a separate timestamped "
             "raw CSV + all-time summary CSV instead of the daily files, and does "
             "NOT touch daily_summary.csv.",
    )
    args = parser.parse_args()

    tz = local_tz()
    now_local = datetime.now(tz) if tz else datetime.now()

    def log(msg):
        print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}")

    if args.all:
        since_epoch = 0
        before_epoch = time.time()
        extracted_str = now_local.date().isoformat()
        fetch_fn = fetch_all_jobs
        log(f"=== K1 Max fleet FULL HISTORY extraction (--all), run on {extracted_str} "
            f"(window: everything Moonraker has on file -> now) ===")
    else:
        if args.date:
            try:
                target_date = datetime.strptime(args.date, "%Y-%m-%d").date()
            except ValueError:
                print(f"ERROR: --date must be YYYY-MM-DD, got '{args.date}'", file=sys.stderr)
                sys.exit(2)
        else:
            target_date = (now_local - timedelta(days=1)).date()

        date_str = target_date.isoformat()
        since_epoch, before_epoch = day_window(target_date, tz)
        fetch_fn = fetch_history
        log(f"=== K1 Max fleet print history extraction — date={date_str} "
            f"(window {epoch_to_local_iso(since_epoch, tz)} -> {epoch_to_local_iso(before_epoch, tz)}) ===")

    try:
        printers = load_printers()
    except InventoryError as exc:
        print(f"FATAL: {exc}", file=sys.stderr)
        sys.exit(1)
    log(f"Fleet inventory: {len(printers)} printer(s) from inventory.ini")

    all_rows = []
    per_printer_summaries = {}
    unreachable = []
    no_history = []

    for hostname, ip in printers:
        log(f"Querying {hostname} ({ip})...")
        result = process_printer(hostname, ip, since_epoch, before_epoch, tz, log, fetch_fn=fetch_fn)
        per_printer_summaries[hostname] = result
        all_rows.extend(result["rows"])
        if not result["reachable"]:
            unreachable.append(hostname)
            continue

        # Reachable but zero jobs: is this a genuinely idle day, or does
        # Moonraker's rotated history simply not reach back this far? Only the
        # first is real data; the second must not be recorded as idle time.
        if not result["rows"] and not args.all:
            oldest = oldest_job_epoch(ip)
            if oldest is not None and oldest > before_epoch:
                log(f"  [{hostname}] NO HISTORY this far back "
                    f"(oldest job on file: {epoch_to_local_iso(oldest, tz)}) — "
                    f"recorded as no-data, NOT as an idle day.")
                result["reachable"] = False   # excluded from totals
                result["no_history"] = True
                no_history.append(hostname)

    # --- Reaching NO printer at all is a failure, not a quiet zero. ---
    # A header-only CSV is indistinguishable from "a real day with no jobs",
    # which is how 42 days of broken runs (2026-06-16 -> 2026-07-28) went
    # unnoticed. Bail out before writing anything, so no misleading file is
    # produced, and exit non-zero so launchd records a failed job.
    if len(unreachable) == len(printers):
        log("!!! FATAL: 0/%d printers reachable — NOT writing any output file." % len(printers))
        log("!!! Every address in inventory.ini failed. The usual cause is a DHCP")
        log("!!! reshuffle. Re-verify with an ARP sweep (NOT nmap — it produces false")
        log("!!! negatives on this WiFi):")
        log("!!!   xargs -P 100 -I{} ping -c1 -W300 {} < /tmp/ips >/dev/null 2>&1")
        log("!!!   arp -a -n | grep fc:ee:28")
        log("!!! then update inventory.ini.")
        print("FATAL: 0/%d printers reachable; inventory.ini is likely stale." % len(printers),
              file=sys.stderr)
        sys.exit(1)

    # Nobody had usable data: either down, or their history had rotated past
    # this date. Writing a zero-row CSV here would read as a real idle day.
    if len(unreachable) + len(no_history) == len(printers):
        log("!!! FATAL: no printer has data for this window "
            "(%d unreachable, %d with rotated-away history) — NOT writing any output."
            % (len(unreachable), len(no_history)))
        print("FATAL: no usable data for this window; nothing written.", file=sys.stderr)
        sys.exit(1)

    # A partially-degraded run still writes its data, but must not look clean.
    if unreachable:
        log("WARNING: %d/%d printers unreachable this run (%s) — figures below "
            "cover only the reachable ones."
            % (len(unreachable), len(printers), ", ".join(unreachable)))
    if no_history:
        log("WARNING: %d/%d printers have no history reaching this date (%s) — "
            "excluded from totals rather than counted as idle."
            % (len(no_history), len(printers), ", ".join(no_history)))

    # --- Write output files. Failure to write is the one thing that should
    # make this script exit non-zero (per the spec: degraded data is fine,
    # but we must be able to persist what we got). ---
    try:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        if args.all:
            raw_csv_path = REPORTS_DIR / f"print_history_ALL_extracted_{extracted_str}.csv"
            summary_csv_path = REPORTS_DIR / f"all_time_summary_extracted_{extracted_str}.csv"
            write_raw_csv(raw_csv_path, all_rows)
            write_all_time_summary_csv(summary_csv_path, per_printer_summaries)
        else:
            raw_csv_path = REPORTS_DIR / f"print_history_{date_str}.csv"
            summary_csv_path = REPORTS_DIR / "daily_summary.csv"
            write_raw_csv(raw_csv_path, all_rows)
            append_summary_csv(summary_csv_path, date_str, per_printer_summaries)
    except OSError as exc:
        print(f"FATAL: could not write output files: {exc}", file=sys.stderr)
        sys.exit(1)

    # --- Fleet-wide rollup to stdout (the daily digest visible in cron.log) ---
    total_completed = sum(r["summary"]["completed_count"] for r in per_printer_summaries.values() if r["reachable"])
    total_cancelled = sum(r["summary"]["cancelled_count"] for r in per_printer_summaries.values() if r["reachable"])
    total_failed = sum(r["summary"]["failed_count"] for r in per_printer_summaries.values() if r["reachable"])
    total_wasted = sum(r["summary"]["wasted_minutes"] for r in per_printer_summaries.values() if r["reachable"])
    total_productive = sum(r["summary"]["productive_minutes"] for r in per_printer_summaries.values() if r["reachable"])
    total_jobs = total_completed + total_cancelled + total_failed
    fleet_success_rate = round((total_completed / total_jobs) * 100, 1) if total_jobs else 0.0

    log("=== Fleet-wide rollup ===")
    log(f"Scope: {'ALL-TIME (full history)' if args.all else 'Date: ' + date_str}")
    log(f"Printers contributing data: {len(printers) - len(unreachable) - len(no_history)}/{len(printers)}"
        + (f"  (unreachable: {', '.join(unreachable)})" if unreachable else "")
        + (f"  (no history this far back: {', '.join(no_history)})" if no_history else ""))
    log(f"Completed: {total_completed}  Cancelled: {total_cancelled}  Failed: {total_failed}")
    log(f"Wasted machine time: {total_wasted} min ({round(total_wasted / 60.0, 2)} h)")
    log(f"Productive machine time: {total_productive} min ({round(total_productive / 60.0, 2)} h)")
    log(f"Fleet success rate: {fleet_success_rate}%")
    log(f"Raw CSV: {raw_csv_path}")
    log(f"Summary CSV{'' if args.all else ' (appended)'}: {summary_csv_path}")

    sys.exit(0)


if __name__ == "__main__":
    main()
