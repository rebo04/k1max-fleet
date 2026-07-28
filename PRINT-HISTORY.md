# K1 Max Fleet — Daily Print History Tracking

Created by Arturo Rebolledo

Tracks production across the Telamon de México K1 Max fleet: how many jobs
completed vs. were cancelled/failed each day, and how much machine+material
time was wasted on the ones that didn't finish.

## Data source

Moonraker's built-in `[history]` component, queried via
`GET /server/history/list` on each printer (port 7125), scoped to a day
window with the `since`/`before` query params. No config changes were
needed to enable this — all 8 printers that currently run Moonraker
(K1MAX2, 3, 4, 5, 6, 7, 10, 11) already return real history data with no
extra setup, regardless of whether their `moonraker.conf` has an explicit
`[history]` section or an `[octoprint_compat]` section instead — Moonraker
enables history tracking by default.

Fields pulled from each job record: `job_id`, `filename`, `status`,
`start_time`, `end_time`, `print_duration`, `total_duration`,
`filament_used`.

### Status classification

| Moonraker `status` | Counted as |
|---|---|
| `completed` | completed |
| `cancelled` | cancelled |
| `error`, `klippy_shutdown`, `klippy_disconnect`, `server_exit` | failed |
| `in_progress`, `interrupted` | excluded (job was still running when the window/connection/service event happened; no usable duration data — not a finished outcome either way) |
| anything else (future/unknown Moonraker status) | excluded, but logged with a note so it's visible instead of silently miscounted |

`server_exit` showed up in real fleet data (a job that was active when
Moonraker itself was restarted/stopped) and is treated as **failed** — the
print did not complete and the time spent is not recoverable, even though
it's not a Klipper-side error.

### What "time wasted" means

For every cancelled or failed job, **wasted time = that job's
`print_duration`** — the actual time the machine spent extruding/moving
with no usable part at the end. `total_duration` (which can include
paused/idle time) is recorded separately in the raw CSV for reference, but
`print_duration` is the headline "wasted minutes" number used everywhere
else (the summary CSV, the stdout rollup).

## Output files

All paths relative to `~/k1max-fleet/`:

- **`reports/print_history_<DATE>.csv`** — one row per job for that day,
  across the whole fleet. Columns: `printer, job_id, filename, status,
  start_time, end_time, total_duration_min, print_duration_min,
  filament_used_g, notes`. Times are rendered in local time (ISO-8601),
  durations in minutes, filament in grams (what Moonraker reports for
  these printers).
- **`reports/daily_summary.csv`** — a running log, one row per
  `(date, printer)`, appended day after day. Columns: `date, printer,
  completed_count, cancelled_count, failed_count, wasted_minutes,
  productive_minutes, success_rate_pct, reachable`. Re-running the script
  for a date that's already in this file replaces that date's rows rather
  than duplicating them, so it's safe to re-run by hand.
- A fleet-wide rollup (totals across all printers, wasted vs. productive
  hours, fleet success rate) is also printed to stdout — this is what
  shows up in `reports/cron.log` for a quick daily digest.

## Running it manually

```bash
cd ~/k1max-fleet
python3 scripts/extract_print_history.py                  # reports on yesterday (default)
python3 scripts/extract_print_history.py --date 2026-06-15  # reports on a specific day
```

Exit code is always `0` on a normal run, even if some printers were
unreachable — that's a degraded-but-successful run and is logged clearly
per-printer. The script only exits non-zero if it genuinely can't write
its output files.

Each printer query has an 8-second timeout and one retry — this fleet has
known intermittent WiFi (K1MAX5, K1MAX11 especially, but it can affect
others transiently too — seen during testing). A printer that drops out
mid-response (truncated JSON) is treated the same as a timeout: retried
once, then skipped with a clear log line, never crashes the run.

## Daily automation (launchd)

Runs automatically every day at **00:30 local time** (reporting on the
prior full day), via a macOS LaunchAgent — **not** cron, which is
deprecated on macOS. This has to run on this Mac specifically because it
needs LAN access to the printers' `172.36.x.x` addresses; a cloud-scheduled
agent has no route to the shop floor network.

- Plist: `~/Library/LaunchAgents/com.arturorebolledo.k1max-print-history.plist`
- Calls `/opt/homebrew/bin/python3` (absolute path — launchd does not load
  your shell profile, so a bare `python3` would not resolve) on
  `~/k1max-fleet/scripts/extract_print_history.py`, no arguments (so it
  always defaults to "yesterday").
- stdout and stderr both go to `~/k1max-fleet/reports/cron.log`.

### Checking it's loaded / ran

```bash
launchctl list | grep k1max
# -    0    com.arturorebolledo.k1max-print-history
# (the "0" is the last exit code; a PID would appear there while running)

launchctl print gui/$(id -u)/com.arturorebolledo.k1max-print-history
# shows program/arguments, calendar interval (Hour=0, Minute=30), paths, last exit code

tail -50 ~/k1max-fleet/reports/cron.log
# the daily digest + per-printer log lines from the most recent run(s)
```

### Important caveat

`StartCalendarInterval` only fires if the Mac is **awake** at 00:30 — it
does not queue a catch-up run on next wake the way `RunAtLoad` would (and
`RunAtLoad` is intentionally *not* set here, so reloading/restarting the
agent during the day doesn't trigger a spurious extra run). If this Mac is
asleep, shut down, or off the shop LAN at 00:30, that day's automatic run
is simply skipped — check `reports/daily_summary.csv` for a gap and run
`python3 scripts/extract_print_history.py --date YYYY-MM-DD` by hand to
backfill if that happens.

### Running it on demand right now

```bash
launchctl kickstart gui/$(id -u)/com.arturorebolledo.k1max-print-history
```

### Disabling / uninstalling

```bash
launchctl bootout gui/$(id -u)/com.arturorebolledo.k1max-print-history
# optionally also remove the plist file entirely:
rm ~/Library/LaunchAgents/com.arturorebolledo.k1max-print-history.plist
```

To re-enable later: re-create/keep the plist and run
`launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.arturorebolledo.k1max-print-history.plist`.

## Printers currently excluded

**K1MAX13TELAMON** (172.36.7.207) and **K1MAX14TELAMON** (172.36.7.215)
don't have Moonraker installed yet (separate, in-progress task, tracked
elsewhere — not part of this tool). They're already included in this
script's printer list, exactly like the other 8. Until Moonraker is
installed on them, every run will just log them as unreachable
(`SKIPPED — network error: ... Connection refused`) and they'll show
`reachable = no` with blank counts in `daily_summary.csv` — completely
harmless, no crash, no special-casing needed. **Once Moonraker is
installed and running on those two, no code change is required** — they
will simply start returning real data on the very next run.

## Known flaky printers

K1MAX5 and K1MAX11 have shown intermittent WiFi/SSH timeouts since initial
fleet setup. During testing of this tool, transient drops were also
observed on other printers (K1MAX2) — the 8-second timeout + one retry
handles this; if a printer is missing from a given day's report, it's
almost always shop-floor network flakiness, not a bug. Re-run manually
with `--date` for that day if you want another attempt at full coverage.
