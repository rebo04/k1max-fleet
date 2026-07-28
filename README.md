# K1 Max Fleet — Ansible Control

Created by Arturo Rebolledo

Fleet management for the Telamon de México K1 Max printers via SSH + Ansible —
run one command across all printers instead of SSH-ing into each one by hand.

## Setup notes (why things are configured this way)

- These printers run an old dropbear sshd (v2019.78) that:
  - does **not** support Ed25519 client keys ("unknown algo" error), and
  - only supports the legacy `ssh-rsa` (SHA-1) signature scheme, not the modern
    `rsa-sha2-256/512` schemes that recent OpenSSH clients prefer by default.
  - Because of this:
    - A dedicated **RSA** key was generated at `~/.ssh/id_rsa_k1max` (not the default Ed25519 key).
    - `~/.ssh/config` has a `Host` block for these 10 IPs forcing `PubkeyAcceptedAlgorithms +ssh-rsa`,
      so plain `ssh <ip>` works directly from your terminal too.
    - `inventory.ini` repeats the same SSH flags via `ansible_ssh_common_args` so Ansible works.
- Root password (`creality_2023`) was used once, interactively, to push the SSH key — it is **not**
  stored anywhere in this repo or in the inventory. All access is now key-based.
- Printers run Buildroot Linux with Python **3.8.2** at `/usr/bin/python3` — older than the
  Python 3.9+ that modern ansible-core requires on managed nodes. Standard modules
  (`ping`, `command`, `fetch`, ...) fail with "Ansible requires Python 3.9 or newer on the target".
  So every playbook here uses `ansible.builtin.raw` for remote commands, and `delegate_to: localhost`
  for any local file writes (e.g. saving pulled logs) — neither needs a modern Python on the printer.
- Klipper/Moonraker init scripts: `/etc/init.d/S55klipper_service`, `/etc/init.d/S56moonraker_service`.
- Print/log data lives under `/usr/data/printer_data/` (config, logs, gcode_files, etc.).

## Printers covered (9 of 13, as of 2026-07-28)

**Working — SSH key + live Moonraker on all of them:**
K1MAX1, 2, 4, 6, 7, 9, 10, 13, 14.

**Absent from the network:** K1MAX3, 5, 8, 11. Nothing with the Creality MAC OUI
(`fc:ee:28`) answers ARP anywhere in `172.36.4.0/22`. CrealityPrint still lists
three stale entries for them (`172.36.6.224`, `172.36.7.198`, `172.36.6.174`) —
those addresses are dead. K1MAX12 is physically dead.

### IPs move — this is the fleet's defining quirk

Shop-floor DHCP has reshuffled every address at least twice (June, then again
before 2026-07-28). **Never hardcode an IP anywhere.** `inventory.ini` is the
single source of truth; all four report scripts read it through
`scripts/fleet_inventory.py`. Ignoring this is what broke the reports for 42 days.

### Re-finding the fleet: use ARP, NOT nmap

**An nmap sweep of this subnet lies.** On 2026-07-28 a scan with
`--host-timeout 20s --max-retries 1` reported "no ports open" for five printers
that were online and actively printing — the shop WiFi is slow enough that
aggressive timeouts produce mass false negatives. It cost an entire wrong
diagnosis ("only 4 printers exist"). ARP works at layer 2 and doesn't depend on
the printer completing a TCP handshake in time:

```bash
for i in 4 5 6 7; do for j in $(seq 0 255); do echo "172.36.$i.$j"; done; done > /tmp/ips
xargs -P 100 -I{} ping -c1 -W300 {} < /tmp/ips >/dev/null 2>&1   # ~1 min
arp -a -n | grep -i fc:ee:28                                      # Creality OUI
curl -s http://<ip>:7125/printer/info                             # which printer it is
```

Use bounded parallelism (`xargs -P 100`). Backgrounding all 1024 pings at once
with `&` overwhelms the shell and never finishes.

CrealityPrint's Device tab is also a fast cross-check — it shows every printer it
can see with its current IP, and it caught printers this scan had missed.

Then edit `inventory.ini` — nothing else needs to change.

### Adding a printer back

Add its `HOSTNAME ansible_host=IP` line to `inventory.ini`, then push the key.
Note `ssh-copy-id` and plain `scp` **do not work** on this firmware — busybox has
no `sftp-server`. Use `cat` over ssh (or `scp -O`):

```bash
cat ~/.ssh/id_rsa_k1max.pub | sshpass -p 'creality_2023' ssh \
  -o PubkeyAcceptedAlgorithms=+ssh-rsa -o StrictHostKeyChecking=no \
  -o PreferredAuthentications=password root@<ip> \
  'mkdir -p /root/.ssh && chmod 700 /root/.ssh && cat >> /root/.ssh/authorized_keys'
```

(install `sshpass` via `brew install sshpass` if needed)

## Usage

```bash
cd ~/k1max-fleet

# Connectivity + uptime check across the whole fleet
ansible-playbook playbooks/ping.yml

# Restart Klipper + Moonraker on everything (interrupts any running print!)
ansible-playbook playbooks/restart-services.yml

# Pull klippy.log + moonraker.log from every printer into ./logs/<hostname>/
ansible-playbook playbooks/pull-logs.yml

# Run any of the above against just one printer
ansible-playbook playbooks/ping.yml -l K1MAX5TELAMON

# Run an ad-hoc one-off command on every printer
ansible k1max -m shell -a "df -h /usr/data"
```

## Dashboard (for everyone, not just this Mac)

```bash
python3 dashboard/server.py          # or double-click dashboard/iniciar-dashboard.command
```

It prints two URLs: `http://localhost:8420` for this Mac and
`http://<lan-ip>:8420` to share with anyone on the shop network. Standard library
only — nothing to install.

What it does: live status of every printer (state, file, progress, temps, ETA),
pulls the **complete** job history from all of them, and draws the charts — jobs
per day, outcomes per printer, wasted hours per printer, and the ten files that
cost the most time. Range filter (7/30/90/all), a table view of the same numbers,
and CSV export.

**Unreachable printer → `CHECK / REPLACE IP ADDRESS`** appears on that printer's
card with a box to type the correct address. Saving writes it straight into
`inventory.ini`, so the nightly reports pick it up too — no second list of
addresses to drift out of sync.

### Why it needs a server instead of just opening the .html

A file opened from disk cannot read the printers. Moonraker's `cors_domains` here
allows `*://localhost:*` and a few vendor hosts, but not `file://` (Origin `null`)
and not this Mac's LAN address — so a browser on anyone else's machine would be
blocked on every request. `server.py` fetches from Moonraker itself, where CORS
doesn't apply, and serves the result same-origin. That is what makes the dashboard
work for everyone **without editing moonraker.conf on nine printers**.

## Daily reporting

`scripts/extract_print_history.py` runs nightly at 00:30 via launchd
(`~/Library/LaunchAgents/com.arturorebolledo.k1max-print-history.plist`) and
writes `reports/print_history_<date>.csv` plus a row per printer in
`reports/daily_summary.csv`. Output goes to `reports/cron.log`.

```bash
python3 scripts/extract_print_history.py                    # yesterday
python3 scripts/extract_print_history.py --date 2026-07-27  # a specific day
python3 scripts/fleet_inventory.py                          # what the scripts see
```

**Failure behaviour** (learned the hard way): if *zero* printers respond, the run
writes **nothing** and exits 1 with a `!!! FATAL` banner in `cron.log`. It used to
write a header-only CSV and exit 0, which is indistinguishable from a real day with
no printing — that is why 42 days of breakage went unnoticed. A partially degraded
run still writes its data but logs a visible `WARNING`.

**"No history" is not "idle".** Moonraker rotates its job history, so a printer can
be perfectly reachable and still have nothing on file for an older date. Counting
that as a zero-production day invents fake idle time. When backfilling, the script
checks each printer's oldest job and records "no history this far back" separately,
excluding it from the totals instead of averaging it in as an idle machine.

## Known quirks

- **Moonraker's init script can vanish — it hit four printers at once.** Around
  2026-07-25/26 a Mainsail auto-update rollback removed
  `/etc/init.d/S56moonraker_service` from K1MAX1, K1MAX4, K1MAX13 and K1MAX14,
  leaving Klipper running (printers usable from the touchscreen, and visible in
  CrealityPrint) but with no API at all — completely invisible to reporting. If a
  printer shows up in CrealityPrint but not in the reports, check this first.
  Fix is to copy the script from a healthy printer:
  ```bash
  ssh root@<healthy-ip> 'cat /etc/init.d/S56moonraker_service' > /tmp/s56
  cat /tmp/s56 | ssh root@<broken-ip> 'cat > /etc/init.d/S56moonraker_service && chmod 755 $_'
  ssh root@<broken-ip> '/etc/init.d/S56moonraker_service start'
  ```
  It takes ~15 s to bind port 7125 (the event loop blocks ~7 s on startup) — don't
  conclude it failed too early.
- **Printer clocks run on UTC+8** (Creality factory default), so log timestamps look
  ~14 h ahead of shop-floor time. Harmless: the history API returns Unix epoch, which
  is correct, and the scripts convert to `America/Mexico_City` themselves.
- **Moonraker history rotates**, but retention varies a lot per printer — from
  ~2 weeks (K1MAX7) to over 2 months (K1MAX4 reaches back to 2026-05-19). Check
  before assuming data is gone: `curl -s 'http://<ip>:7125/server/history/list?limit=1&order=asc'`.
- K1MAX5 and K1MAX11 showed intermittent WiFi packet loss / SSH banner timeouts during
  setup. If a playbook run fails on just those two, it's almost certainly network
  flakiness on the shop floor — retry rather than assuming the SSH config broke.
