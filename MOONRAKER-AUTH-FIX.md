# Moonraker / Mainsail Access Fix — Report

Created by Arturo Rebolledo

## Root cause

Moonraker's `[authorization]` → `trusted_clients` list in `moonraker.conf` was inconsistent
across the fleet. Some printers only trusted `172.36.7.0/24`, and one (K1MAX11) had no
`172.36.x.x` entry at all — so requests from the controller machine (`172.36.6.96`, on the
`.6.x` subnet) got `401 Unauthorized`. Mainsail's web UI (port 80, nginx) was unaffected —
it doesn't enforce the same client-IP allowlist — so the web UI always loaded fine; only
direct API calls (curl/Ansible/scripts) were blocked.

## What was changed

| Printer | IP | Before | Action | After |
|---|---|---|---|---|
| K1MAX2TELAMON | 172.36.6.169 | only `172.36.7.0/24` trusted | added `172.36.0.0/16` to `trusted_clients`, restarted Moonraker | ✅ HTTP 200 |
| K1MAX3TELAMON | 172.36.6.174 | only `172.36.7.0/24` trusted | added `172.36.0.0/16`, restarted Moonraker | ✅ HTTP 200 |
| K1MAX4TELAMON | 172.36.6.147 | only `172.36.7.0/24` trusted | added `172.36.0.0/16`, restarted Moonraker (see note below) | ✅ HTTP 200 |
| K1MAX5TELAMON | 172.36.6.78 | already had `172.36.0.0/16` | none needed | ✅ HTTP 200 (unchanged) |
| K1MAX6TELAMON | 172.36.7.209 | already had `172.36.0.0/16` **and** `0.0.0.0/0` | none needed | ✅ HTTP 200 (unchanged) — **see security note** |
| K1MAX7TELAMON | 172.36.6.29 | only `172.36.7.0/24` trusted | added `172.36.0.0/16`, restarted Moonraker (see note below) | ✅ HTTP 200 |
| K1MAX10TELAMON | 172.36.7.196 | already had `172.36.0.0/16` | none needed | ✅ HTTP 200 (unchanged) |
| K1MAX11TELAMON | 172.36.6.224 | no `172.36.x` entry at all | added `172.36.0.0/16`, restarted Moonraker | ✅ HTTP 200 |
| K1MAX13TELAMON | 172.36.7.207 | **Moonraker/Mainsail/nginx not installed** | none — out of scope, see below | ❌ still N/A |
| K1MAX14TELAMON | 172.36.7.215 | **Moonraker/Mainsail/nginx not installed** | none — out of scope, see below | ❌ still N/A |

Every edited `moonraker.conf` was backed up first, in place, as
`moonraker.conf.bak.<timestamp>` in the same `/usr/data/printer_data/config/` folder.

**No Klipper restarts were performed.** All active prints (most printers were mid-print
during this fix) were undisturbed — Moonraker is just the API/web layer; Klipper continued
controlling each print directly throughout.

### Note: restart hiccup on K1MAX4 and K1MAX7

On these two, `/etc/init.d/S56moonraker_service restart` stopped Moonraker (clean
SIGTERM/shutdown in the log) but it didn't come back up — no process running afterward.
Running `... start` immediately after fixed it (Moonraker came up fine). Cause not fully
diagnosed (looked like a stop/start race in that particular init script), but a `restart`
that silently fails to relaunch on these two specific units is worth knowing about if you
ever restart Moonraker on them again — check `ps | grep moonraker` afterward and `start` it
manually if needed.

## Flag for you to decide on

**K1MAX6TELAMON's `trusted_clients` includes a literal `0.0.0.0/0`** — meaning Moonraker
on that printer accepts unauthenticated API access from *any* IP address, not just your
internal LAN. If this printer is reachable from outside the shop network (e.g. port-forwarded,
VPN'd, exposed some other way), that's a real exposure. I did not touch it, since it's
possible this was set intentionally (e.g. for a remote monitoring tool) and changing it
wasn't part of what you asked for — but you may want to tighten it to match the other
printers (`172.36.0.0/16` only) unless you specifically need broader access there.

## Out of scope: K1MAX13 and K1MAX14

These two have no Moonraker, no Mainsail, and no nginx installed/running at all — this
isn't an auth misconfiguration, the whole web/API layer is simply absent on these two units
(different firmware/setup state than the other 8). Installing Moonraker+Mainsail is a much
bigger change (downloading/building components, more risk to a live printer) and wasn't
attempted. Let me know if you want that done — it'd be a separate, deliberate task.

## Verification (final)

All 8 printers with Moonraker now return clean `HTTP 200` JSON from the controller machine
with no API key, and Mainsail's web UI (port 80) was already working on all 8 throughout.
