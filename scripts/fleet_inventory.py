#!/usr/bin/env python3
"""
fleet_inventory.py — single source of truth for K1 Max printer addresses.

Created by Arturo Rebolledo

Why this exists
---------------
Printer IPs used to live in two places: inventory.ini (for Ansible) and a
hardcoded PRINTERS list inside each report script. The shop-floor DHCP
reshuffles the fleet every few weeks, and the two lists drifted apart —
the report scripts kept querying addresses that had not belonged to a
printer since June. Every nightly run reached 0/13 printers and wrote a
header-only CSV, which looks exactly like "a day with no printing". That
went unnoticed for 42 days (2026-06-16 -> 2026-07-28).

So: inventory.ini is now the only place addresses are written down, and
everything reads them through here.

Usage
-----
    from fleet_inventory import load_printers
    printers = load_printers()          # [("K1MAX1TELAMON", "172.36.6.11"), ...]

Parsing notes
-------------
- Reads every host group in the file, not just [k1max]. Printers that are
  on the network but have no working root SSH live in [k1max_httponly];
  Ansible must skip them but Moonraker reporting must not.
- ":vars" / ":children" sections are metadata, not hosts, and are skipped.
- Raises InventoryError on a missing file or an inventory with no hosts.
  A fleet with zero printers is always a bug (a typo, a bad path, an empty
  file) and must be loud, never an empty result that reads as "no data".
"""

import re
from pathlib import Path

INVENTORY_PATH = Path(__file__).resolve().parent.parent / "inventory.ini"

# "K1MAX1TELAMON  ansible_host=172.36.6.11" -> ("K1MAX1TELAMON", "172.36.6.11")
_HOST_RE = re.compile(
    r"^(?P<name>\S+)\s+.*?\bansible_host\s*=\s*(?P<ip>\d{1,3}(?:\.\d{1,3}){3})\b"
)

_IP_RE = re.compile(r"^(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}"
                    r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)$")


class InventoryError(RuntimeError):
    """Inventory file is missing, unreadable, or contains no usable hosts."""


def load_printers(path=None):
    """Return [(hostname, ip), ...] for every printer defined in the inventory.

    Order follows the file, so log output stays stable run to run.
    """
    path = Path(path) if path is not None else INVENTORY_PATH

    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise InventoryError(f"could not read inventory at {path}: {exc}") from exc

    printers = []
    seen = set()
    in_host_section = False

    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue

        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            # [group:vars] and [group:children] hold settings, not hosts.
            in_host_section = ":" not in section
            continue

        if not in_host_section:
            continue

        match = _HOST_RE.match(line)
        if not match:
            continue

        name, ip = match.group("name"), match.group("ip")
        if name in seen:  # same printer listed in two groups — keep first
            continue
        seen.add(name)
        printers.append((name, ip))

    if not printers:
        raise InventoryError(
            f"no printers with an ansible_host= address found in {path}. "
            "An empty fleet is always a bug — check the file is not truncated "
            "and that host lines look like 'K1MAX1TELAMON  ansible_host=1.2.3.4'."
        )

    return printers


def set_printer_ip(name, ip, path=None):
    """Point `name` at `ip` in the inventory, adding the host if it's new.

    Rewrites the one line in place so comments, groups and vars survive. This
    is how the dashboard's "replace IP address" box persists a correction: the
    inventory stays the single source of truth instead of the dashboard
    growing a second, competing list of addresses.

    Returns "updated" or "added".
    """
    path = Path(path) if path is not None else INVENTORY_PATH

    if not _IP_RE.match(ip):
        raise InventoryError(f"'{ip}' is not a valid IPv4 address")
    if not name or not name.strip() or any(c.isspace() for c in name.strip()):
        raise InventoryError("printer name must be a single word, e.g. K1MAX4TELAMON")
    name = name.strip()

    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise InventoryError(f"could not read inventory at {path}: {exc}") from exc

    in_host_section = False
    for i, raw in enumerate(lines):
        stripped = raw.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_host_section = ":" not in stripped[1:-1]
            continue
        if not in_host_section or not stripped or stripped.startswith(("#", ";")):
            continue
        match = _HOST_RE.match(stripped)
        if match and match.group("name") == name:
            lines[i] = re.sub(
                r"\bansible_host\s*=\s*\d{1,3}(?:\.\d{1,3}){3}\b",
                f"ansible_host={ip}",
                raw,
            )
            _write_lines(path, lines)
            return "updated"

    # New host: append to the [k1max] group, right after its last host line.
    try:
        group_at = next(i for i, l in enumerate(lines) if l.strip() == "[k1max]")
    except StopIteration:
        raise InventoryError(f"no [k1max] group found in {path}")

    insert_at = group_at + 1
    for i in range(group_at + 1, len(lines)):
        if lines[i].strip().startswith("["):
            break
        if _HOST_RE.match(lines[i].strip()):
            insert_at = i + 1

    lines.insert(insert_at, f"{name} ansible_host={ip}")
    _write_lines(path, lines)
    return "added"


def _write_lines(path, lines):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(path)  # atomic, so a crash mid-write can't truncate the inventory


if __name__ == "__main__":
    for hostname, ip in load_printers():
        print(f"{hostname:16} {ip}")
