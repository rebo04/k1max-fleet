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

## Running it on another machine

Any PC on the shop network can host the dashboard — it does not have to be
Arturo's MacBook. **One command does everything**: installs Python/Git/gh/OpenSSH
if missing, signs into GitHub once, clones, and starts the server.

**Windows** (PowerShell):

```powershell
irm https://gist.githubusercontent.com/rebo04/518fd51fb74caec420f962d0d8d18be5/raw/instalar.ps1 | iex
```

**Mac / Linux**:

```bash
curl -fsSL https://gist.githubusercontent.com/rebo04/518fd51fb74caec420f962d0d8d18be5/raw/instalar.sh -o /tmp/k1max.sh && bash /tmp/k1max.sh
```

Safe to re-run — it updates instead of reinstalling. Full walkthrough and a
troubleshooting table in [INSTALAR.md](INSTALAR.md).

Already cloned? Then just:

```bash
python3 dashboard/server.py          # Windows: py dashboard\server.py
```

It prints the URL to share. Whoever runs it must be on the same network as the
printers — the server is what talks to them.

**Windows notes:** install Python from python.org and tick *"Add python.exe to
PATH"*. Use `py` instead of `python3`. Allow Python through the Windows Firewall
when prompted, or nobody else will be able to reach the dashboard.

**Keep it running:** the dashboard lives only while the process is up. On a PC
that stays on, run it from a terminal you leave open, or set it up as a service
(Task Scheduler on Windows, a systemd unit on Linux, `launchd` on macOS).

The one thing to keep in sync is `inventory.ini` — that is where the addresses
live. If someone corrects an IP in the dashboard on machine A, commit and push it
so machine B gets it too (`git add inventory.ini && git commit && git push`).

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

### Moonraker falls over — the server fixes it by itself

This is the fleet's most expensive failure because it hides: Klipper keeps
running, so the printer goes on printing and still shows in CrealityPrint, while
its API is gone and it silently disappears from every report. Four printers sat
like that for days in July 2026.

The dashboard now repairs it automatically. When a printer stops responding, the
server SSHes in, reinstalls `/etc/init.d/S56moonraker_service` if an update
deleted it, starts the service, and waits for port 7125 to actually answer — all
in the background, so the page never blocks. You do nothing; the card goes green
on the next 20-second poll and says it was repaired automatically.

**A running print is not interrupted.** Klipper owns the print as a separate
process; Moonraker is only the API in front of it and reconnects to the job when
it comes back. Verified on a printer at 47% — it finished the job untouched.

Guards: one attempt at a time per printer, 5 minutes between attempts, and it
stops retrying after 3 consecutive failures so a printer that is genuinely gone
(wrong IP, powered off) is not hammered forever. A manual repair clears that
back-off. Only addresses already in `inventory.ini` can be targeted — the page is
open to anyone on the shop LAN, so it must not become a way to SSH into arbitrary
hosts.

There is also a **⚕ Reparar Moonraker** button on a down card for when you want to
force it, and a standalone script:

```bash
python3 scripts/fix_moonraker.py 172.36.6.11   # one printer
python3 scripts/fix_moonraker.py --all         # check/repair the whole fleet
```

Disable the automatic behaviour with `python3 dashboard/server.py --no-auto-fix`.

**Requirements:** the SSH key at `~/.ssh/id_rsa_k1max` (or point `K1MAX_SSH_KEY`
at it) and an `ssh` binary on the machine running the server. Without the key the
dashboard still works — it just cannot repair, and says so at startup. On Windows,
enable *Settings → Apps → Optional Features → OpenSSH Client*.

### When a printer's IP changes

DHCP moves these printers every few weeks, so the dashboard is built around
fixing addresses by hand — quickly, from the page, with no scanning tools:

- **A printer stopped responding** → its card turns red with
  **`CHECK / REPLACE IP ADDRESS`**, the concrete reason ("Host unreachable",
  "Connection refused — Moonraker is not running"), and a box for the new address.
- **Any printer, any time** → *Cambiar IP* on its card. Useful when you moved a
  machine on purpose and it is still answering on the old address.
- **A printer that isn't listed yet** → *+ Agregar impresora* above the cards;
  enter a name and an IP.

Every one of these writes straight into `inventory.ini` and immediately probes
the new address, telling you whether it actually answered and which printer it
is. There is no second list of addresses anywhere — the nightly reports and
Ansible read the same file, so fixing it here fixes it everywhere.

To find a printer's current address: its touchscreen shows it under
*Settings → Network*, and CrealityPrint's Device tab lists every printer it can
see with the IP it is using.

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
