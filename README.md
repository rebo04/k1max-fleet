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

## Printers covered (10 of 14+)

K1MAX2, 3, 4, 5, 6, 7, 10, 11, 13, 14 — TELAMON.

K1MAX1, 8, 9, 12 are **not yet in the inventory** — add their `HOSTNAME ansible_host=IP` line to
`inventory.ini` once you have the IPs, then push the key:

```bash
sshpass -p 'creality_2023' ssh-copy-id -o StrictHostKeyChecking=no -i ~/.ssh/id_rsa_k1max.pub root@<ip>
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

## Known quirk

K1MAX5 and K1MAX11 showed intermittent WiFi packet loss / SSH banner timeouts during setup.
If a playbook run fails on just those two, it's almost certainly network flakiness on the shop
floor — retry rather than assuming the SSH config broke.
