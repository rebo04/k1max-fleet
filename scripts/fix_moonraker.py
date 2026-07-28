#!/usr/bin/env python3
"""
fix_moonraker.py — bring Moonraker back up on a K1 Max, given only its IP.

Created by Arturo Rebolledo

    python3 scripts/fix_moonraker.py 172.36.6.11    # one printer
    python3 scripts/fix_moonraker.py --all          # every printer in inventory.ini

The dashboard calls this too (the "Reparar Moonraker" button on a down card).

Why this exists
---------------
Moonraker dies on this fleet in a way that hides itself: Klipper keeps running,
so the printer goes on printing and still shows up in CrealityPrint, but the API
is gone — which means it silently vanishes from every report. Around 2026-07-25
a Mainsail auto-update rollback deleted `/etc/init.d/S56moonraker_service` from
four printers at once and nobody noticed for days.

The three failure modes seen in practice, and what this does about them:

1. **Init script deleted** (the Mainsail rollback). Reinstalled from the copy
   kept next to this file, `scripts/S56moonraker_service`.
2. **Service simply not running.** Started.
3. **`restart` stops without relaunching** — a known quirk of this init script.
   So this never calls `restart`; it stops (if needed) and then calls `start`,
   and verifies the port actually came up rather than trusting the exit code.

Restarting Moonraker does NOT interrupt a running print. Klipper owns the print
and runs as a separate process (`S55klipper_service`); Moonraker is only the API
in front of it, and reconnects to the running job when it comes back.

Requirements: the SSH key at ~/.ssh/id_rsa_k1max (override with K1MAX_SSH_KEY)
and an `ssh` binary. On Windows, OpenSSH ships with Windows 10+ — enable it under
Settings → Apps → Optional Features if `ssh` is not found.
"""

import argparse
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
INIT_SCRIPT_SRC = HERE / "S56moonraker_service"
INIT_SCRIPT_DEST = "/etc/init.d/S56moonraker_service"
MOONRAKER_PORT = 7125

SSH_TIMEOUT = 25
PORT_WAIT_SEC = 30      # startup takes ~15-20 s in practice; 30 leaves margin
PORT_POLL_SEC = 3       # without making a dead attempt cost a whole minute
START_ATTEMPTS = 3      # a fresh Moonraker is occasionally SIGTERMed on boot

_IP_RE = re.compile(r"^(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}"
                    r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)$")


BUNDLED_KEY = HERE.parent / "keys" / "id_rsa_k1max"


def ssh_key_path():
    """Locate the fleet SSH key, installing the bundled copy on first run.

    Order: $K1MAX_SSH_KEY, then ~/.ssh/id_rsa_k1max, then the copy shipped in
    this repo (keys/id_rsa_k1max).

    The bundled copy cannot be used straight out of a `git clone`: git writes
    files 0644, and OpenSSH flatly refuses a private key that other users can
    read ("UNPROTECTED PRIVATE KEY FILE"). So it is copied into the user's own
    ~/.ssh with 0600 the first time, which is both what ssh wants and where
    anyone would look for it later. Returns the path to use, whether or not it
    ended up existing — callers check .exists() and report accordingly.
    """
    env = os.environ.get("K1MAX_SSH_KEY")
    if env:
        return Path(env).expanduser()

    installed = Path.home() / ".ssh" / "id_rsa_k1max"
    if installed.exists():
        return installed

    if BUNDLED_KEY.exists():
        try:
            installed.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.chmod(installed.parent, 0o700)
            except OSError:
                pass  # Windows ignores POSIX modes; the user's own dir is fine
            installed.write_bytes(BUNDLED_KEY.read_bytes())
            os.chmod(installed, 0o600)
            print(f"[setup] Llave SSH instalada en {installed} (desde el repo).",
                  flush=True)
            return installed
        except OSError as exc:
            print(f"[setup] No se pudo instalar la llave en {installed}: {exc}",
                  flush=True)
            return BUNDLED_KEY  # try it as-is; ssh will say if perms block it

    return installed


def ssh_args(ip, key):
    return [
        "ssh",
        "-i", str(key),
        # This firmware runs dropbear 2019.78: no Ed25519, and only the legacy
        # ssh-rsa signature scheme that modern OpenSSH disables by default.
        "-o", "PubkeyAcceptedAlgorithms=+ssh-rsa",
        "-o", "ConnectTimeout=10",
        "-o", "StrictHostKeyChecking=no",
        "-o", "BatchMode=yes",          # never hang waiting for a password prompt
        f"root@{ip}",
    ]


def run_ssh(ip, key, remote_cmd, stdin_data=None, timeout=SSH_TIMEOUT):
    """Run one command on the printer. Returns (ok, stdout+stderr).

    remote_cmd is a fixed string written by this file — never built from
    user input. The IP is validated as an IPv4 literal before it gets here,
    and nothing is passed through a local shell (no shell=True).
    """
    try:
        proc = subprocess.run(
            ssh_args(ip, key) + [remote_cmd],
            input=stdin_data,
            capture_output=True, text=True, timeout=timeout,
        )
    except FileNotFoundError:
        return False, ("No se encontró el comando 'ssh'. En Windows actívalo en "
                       "Configuración → Aplicaciones → Características opcionales "
                       "→ Cliente OpenSSH.")
    except subprocess.TimeoutExpired:
        return False, f"La conexión SSH a {ip} excedió {timeout}s."
    out = (proc.stdout or "") + (proc.stderr or "")
    return proc.returncode == 0, out.strip()


def moonraker_up(ip, timeout=4):
    """Does Moonraker answer on this address? Returns its hostname or None."""
    try:
        url = f"http://{ip}:{MOONRAKER_PORT}/printer/info"
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))["result"]["hostname"]
    except Exception:
        return None


def wait_for_port(ip, seconds=PORT_WAIT_SEC):
    deadline = time.time() + seconds
    while time.time() < deadline:
        host = moonraker_up(ip)
        if host:
            return host
        time.sleep(PORT_POLL_SEC)
    return None


def fix(ip, key=None, log=None):
    """Diagnose and repair Moonraker on one printer.

    Returns {"ok": bool, "ip": str, "hostname": str|None, "steps": [str],
             "error": str|None, "already_ok": bool}
    """
    steps = []

    def note(msg):
        steps.append(msg)
        if log:
            log(msg)

    if not _IP_RE.match(str(ip or "").strip()):
        return {"ok": False, "ip": ip, "hostname": None, "steps": [],
                "error": f"'{ip}' no es una dirección IPv4 válida.", "already_ok": False}
    ip = str(ip).strip()
    key = Path(key) if key else ssh_key_path()

    # 0. Maybe it is fine already and the report was stale.
    host = moonraker_up(ip)
    if host:
        note(f"Moonraker ya responde en {ip} ({host}). No hacía falta reparar.")
        return {"ok": True, "ip": ip, "hostname": host, "steps": steps,
                "error": None, "already_ok": True}

    note(f"Moonraker no responde en {ip}. Entrando por SSH…")

    if not key.exists():
        return {"ok": False, "ip": ip, "hostname": None, "steps": steps,
                "error": (f"No se encontró la llave SSH ({key}) ni la copia del "
                          f"repositorio en {BUNDLED_KEY}. ¿Está completo el clon?"),
                "already_ok": False}
    if shutil.which("ssh") is None:
        return {"ok": False, "ip": ip, "hostname": None, "steps": steps,
                "error": ("No se encontró el comando 'ssh'. En Windows actívalo en "
                          "Configuración → Aplicaciones → Características opcionales."),
                "already_ok": False}

    # 1. Can we get in at all? Distinguish "wrong IP" from "Moonraker died".
    ok, out = run_ssh(ip, key, "echo __ssh_ok__ && hostname")
    if not ok or "__ssh_ok__" not in out:
        low = out.lower()
        if "permission denied" in low:
            err = (f"SSH rechazó la llave en {ip}. Habilita root en la pantalla "
                   f"(Ajustes → cuenta root) y vuelve a empujar la llave.")
        elif "timed out" in low or "no route" in low or "refused" in low:
            err = (f"No hay nada accesible en {ip}. Probablemente la IP cambió — "
                   f"corrígela con 'Cambiar IP' en la tarjeta.")
        else:
            err = f"No se pudo entrar por SSH a {ip}: {out[:200]}"
        return {"ok": False, "ip": ip, "hostname": None, "steps": steps,
                "error": err, "already_ok": False}

    printer_name = out.replace("__ssh_ok__", "").strip() or ip
    note(f"SSH ok — es {printer_name}.")

    # 2. Is the init script there? This is the failure that bit four printers.
    ok, _ = run_ssh(ip, key, f"test -f {INIT_SCRIPT_DEST}")
    if not ok:
        note("Falta /etc/init.d/S56moonraker_service (lo borró una actualización). Reinstalando…")
        try:
            script = INIT_SCRIPT_SRC.read_text(encoding="utf-8")
        except OSError as exc:
            return {"ok": False, "ip": ip, "hostname": None, "steps": steps,
                    "error": f"No se pudo leer {INIT_SCRIPT_SRC}: {exc}", "already_ok": False}
        # busybox has no sftp-server, so scp/ssh-copy-id do not work here.
        ok, out = run_ssh(ip, key, f"cat > {INIT_SCRIPT_DEST} && chmod 755 {INIT_SCRIPT_DEST}",
                          stdin_data=script)
        if not ok:
            return {"ok": False, "ip": ip, "hostname": None, "steps": steps,
                    "error": f"No se pudo instalar el init script: {out[:200]}",
                    "already_ok": False}
        note("Init script reinstalado (755).")
    else:
        note("El init script existe.")

    # 3. Start it, and be willing to try more than once.
    #
    # Two things make a single `start` unreliable here:
    #  - A stale /var/run/moonraker.pid survives a crash. The init script's
    #    `stop` then fails with "No such process", exits 1 and leaves the file
    #    behind, which confuses the next start. So the pidfile is cleared when
    #    no process actually matches it.
    #  - A freshly started Moonraker is sometimes SIGTERMed within ~100 ms
    #    (seen on K1MAX4 on 2026-07-28; the firmware has its own supervisors
    #    poking at services). Retrying simply works.
    #
    # Never `restart` — on this firmware it stops without relaunching.
    last_detail = ""
    for attempt in range(1, START_ATTEMPTS + 1):
        running, _ = run_ssh(ip, key, 'pgrep -f moonraker.py >/dev/null')
        if running:
            note("Ya hay un proceso; deteniéndolo para arrancar limpio…")
            run_ssh(ip, key, f"{INIT_SCRIPT_DEST} stop")
            time.sleep(2)
        else:
            # No process, so any pidfile left over is stale and only gets in
            # the way. Removing it is safe precisely because nothing matches it.
            run_ssh(ip, key, "rm -f /var/run/moonraker.pid")

        note(f"Arrancando el servicio… (intento {attempt} de {START_ATTEMPTS})")
        ok, out = run_ssh(ip, key, f"{INIT_SCRIPT_DEST} start")
        if not ok:
            last_detail = f"el arranque devolvió error: {out[:160]}"
            continue

        # 4. Trust the port, not the exit code.
        note(f"Esperando a que abra el puerto {MOONRAKER_PORT} (tarda ~15-20 s)…")
        host = wait_for_port(ip)
        if host:
            break

        alive, _ = run_ssh(ip, key, 'pgrep -f moonraker.py >/dev/null')
        last_detail = ("el proceso murió tras arrancar" if not alive
                       else "arrancó pero no abrió el puerto a tiempo")
        note(f"No respondió: {last_detail}.")
    else:
        host = None

    if not host:
        tail_ok, tail = run_ssh(
            ip, key, "tail -6 /usr/data/printer_data/logs/moonraker.log 2>/dev/null")
        return {"ok": False, "ip": ip, "hostname": None, "steps": steps,
                "error": (f"No se pudo levantar Moonraker tras {START_ATTEMPTS} "
                          f"intentos ({last_detail}). Últimas líneas del log:\n"
                          + (tail if tail_ok else "(sin log)")),
                "already_ok": False}

    note(f"Listo — Moonraker responde: {host}.")
    return {"ok": True, "ip": ip, "hostname": host, "steps": steps,
            "error": None, "already_ok": False}


def main():
    ap = argparse.ArgumentParser(description="Levanta Moonraker en una K1 Max por SSH.")
    ap.add_argument("ip", nargs="?", help="IP de la impresora")
    ap.add_argument("--all", action="store_true",
                    help="Revisar y reparar todas las de inventory.ini")
    ap.add_argument("--key", default=None, help="Ruta a la llave SSH")
    args = ap.parse_args()

    if not args.all and not args.ip:
        ap.error("da una IP, o usa --all")

    targets = []
    if args.all:
        sys.path.insert(0, str(HERE))
        from fleet_inventory import load_printers, InventoryError
        try:
            targets = load_printers()
        except InventoryError as exc:
            print(f"FATAL: {exc}", file=sys.stderr)
            sys.exit(1)
    else:
        targets = [(args.ip, args.ip)]

    failures = 0
    for name, ip in targets:
        print(f"\n=== {name} ({ip}) ===")
        res = fix(ip, key=args.key, log=lambda m: print(f"  {m}"))
        if not res["ok"]:
            failures += 1
            print(f"  ERROR: {res['error']}")

    if failures:
        print(f"\n{failures} impresora(s) sin reparar.")
        sys.exit(1)
    print("\nTodas OK.")


if __name__ == "__main__":
    main()
