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

## Printers covered (4 of 11, as of 2026-07-28)

**On the network and fully working:** K1MAX1, K1MAX2, K1MAX7, K1MAX10.

**Absent:** K1MAX3, 4, 5, 6, 8, 9, 11, 13, 14 — powered off or on another VLAN.
Not a config problem: a sweep of all 1024 addresses in `172.36.4.0/22` found only
4 devices with the Creality MAC OUI (`fc:ee:28`), and they are the 4 above.
K1MAX12 is physically dead.

### IPs move — this is the fleet's defining quirk

Shop-floor DHCP has reshuffled every address at least twice (June, then again
before 2026-07-28). **Never hardcode an IP anywhere.** `inventory.ini` is the
single source of truth; the report scripts read it through
`scripts/fleet_inventory.py`. Ignoring this is what broke the reports for 42 days
(see `reports/corridas-rotas-2026-06-16_2026-07-12/LEEME.md`).

To re-find the fleet after the next reshuffle:

```bash
nmap -n -Pn -T4 --open -p 22,80,7125 172.36.4.0/22   # ~6 min
curl -s http://<ip>:7125/printer/info                 # returns the hostname
arp -a -n | grep fc:ee:28                             # Creality OUI
```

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

## Known quirks

- **Moonraker's init script can vanish.** On 2026-07-26 a Mainsail auto-update
  rollback removed `/etc/init.d/S56moonraker_service` from K1MAX1, leaving Klipper
  running (printer usable from the touchscreen) but no API at all — invisible to
  reporting. Fix is to copy the script from a healthy printer:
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
- **Moonraker history rotates.** Only ~70–240 jobs are retained per printer (roughly
  2 weeks at current volume). Backfilling further back than that is not possible —
  which is why the June gap is permanent.
- K1MAX5 and K1MAX11 showed intermittent WiFi packet loss / SSH banner timeouts during
  setup. If a playbook run fails on just those two, it's almost certainly network
  flakiness on the shop floor — retry rather than assuming the SSH config broke.
