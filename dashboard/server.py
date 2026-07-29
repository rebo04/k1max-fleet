#!/usr/bin/env python3
"""
server.py — K1 Max fleet dashboard.

Created by Arturo Rebolledo

Run it, open the URL it prints, share that URL with anyone on the shop LAN.

    python3 dashboard/server.py            # port 8420
    python3 dashboard/server.py --port 9000

Why a server and not just an .html file
---------------------------------------
A plain HTML file opened from disk cannot read the printers. Moonraker's
`cors_domains` on this fleet allows `*://localhost:*` and a few vendor hosts,
but not `file://` (Origin: null) and not this Mac's LAN address — so a browser
on someone else's machine would be blocked on every request.

This server fetches from Moonraker itself (server-to-server, where CORS does
not apply) and hands the result to the page as same-origin JSON. That makes the
dashboard work for *everyone* on the network without touching the printers'
config — no editing moonraker.conf on nine machines, no restarting Moonraker,
nothing to undo later.

Addresses come from ../inventory.ini, and the "replace IP address" box writes
back to that same file. The inventory stays the one place addresses live.

Standard library only — nothing to install.
"""

import argparse
import json
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from fleet_inventory import load_printers, set_printer_ip, InventoryError  # noqa: E402
from fix_moonraker import fix as fix_moonraker, ssh_key_path  # noqa: E402

HERE = Path(__file__).resolve().parent
INDEX_HTML = HERE / "index.html"

MOONRAKER_PORT = 7125
STATUS_TIMEOUT = 6      # live status: must stay snappy, the page polls it
HISTORY_TIMEOUT = 20    # history: bigger payload, allow more room
HISTORY_PAGE = 100
HISTORY_MAX_PAGES = 60  # 6000 jobs per printer is far beyond what they retain

FAILED_STATUSES = {"error", "klippy_shutdown", "klippy_disconnect", "server_exit"}
EXCLUDED_STATUSES = {"in_progress", "interrupted"}

_history_cache = {"data": None, "at": 0.0}
_history_lock = threading.Lock()
HISTORY_TTL = 90  # seconds; re-fetching nine printers on every page action is rude

# ---------------------- automatic Moonraker repair ---------------------
# Moonraker dies on this fleet in a way that hides itself: Klipper keeps
# printing, so the machine looks fine on the shop floor while silently
# vanishing from every report. Waiting for a human to notice is exactly how
# four printers stayed invisible for days. So the server repairs it itself.
#
# Guards: one attempt at a time per printer, a cooldown between attempts, and
# it gives up after repeated failures so a genuinely absent printer (wrong IP,
# powered off) is not retried forever. Repair never touches Klipper, so a
# running print is unaffected.
AUTO_FIX = True
AUTOFIX_COOLDOWN = 300      # seconds between attempts on the same printer
AUTOFIX_MAX_FAILURES = 3    # consecutive failures before backing off entirely

_autofix = {}               # ip -> attempt bookkeeping
_autofix_lock = threading.Lock()


def autofix_state(ip):
    return _autofix.setdefault(ip, {
        "last_attempt": 0.0, "running": False, "failures": 0,
        "last_result": None, "given_up": False,
    })


def maybe_autofix(name, ip):
    """Kick off a repair in the background if this printer is due for one."""
    if not AUTO_FIX:
        return
    now = time.time()
    with _autofix_lock:
        st = autofix_state(ip)
        if st["running"] or st["given_up"]:
            return
        if now - st["last_attempt"] < AUTOFIX_COOLDOWN:
            return
        st["running"] = True
        st["last_attempt"] = now

    def work():
        try:
            res = fix_moonraker(ip)
        except Exception as exc:  # a bug here must not take the server down
            res = {"ok": False, "error": f"Error inesperado: {exc}", "steps": [],
                   "hostname": None, "already_ok": False}

        with _autofix_lock:
            st = autofix_state(ip)
            st["running"] = False
            if res.get("ok"):
                st["failures"] = 0
            else:
                st["failures"] += 1
                if st["failures"] >= AUTOFIX_MAX_FAILURES:
                    st["given_up"] = True
            st["last_result"] = {
                "ok": bool(res.get("ok")),
                "at": time.time(),
                "hostname": res.get("hostname"),
                "error": res.get("error"),
                "steps": res.get("steps", []),
                "already_ok": bool(res.get("already_ok")),
                "failures": st["failures"],
                "given_up": st["given_up"],
            }

        if res.get("ok"):
            with _history_lock:
                _history_cache.update(data=None, at=0.0)
            print(f"[auto-fix] {name} ({ip}): Moonraker levantado.", flush=True)
        else:
            print(f"[auto-fix] {name} ({ip}): FALLÓ — {res.get('error')}", flush=True)

    threading.Thread(target=work, daemon=True, name=f"autofix-{ip}").start()


def autofix_report(ip):
    """What the page should show about repair attempts on this printer."""
    with _autofix_lock:
        st = _autofix.get(ip)
        if not st:
            return None
        return {"running": st["running"], "given_up": st["given_up"],
                "failures": st["failures"], "last_result": st["last_result"]}


def moonraker(ip, path, timeout):
    url = f"http://{ip}:{MOONRAKER_PORT}{path}"
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def describe_error(exc):
    """Turn a networking exception into something an operator can act on."""
    if isinstance(exc, urllib.error.HTTPError):
        return f"Moonraker replied HTTP {exc.code}"
    reason = getattr(exc, "reason", exc)
    text = str(reason).lower()
    if "timed out" in text or isinstance(exc, socket.timeout):
        return "No response (timed out)"
    if "refused" in text:
        return "Connection refused — Moonraker is not running on this address"
    if "no route" in text or "unreachable" in text or "host is down" in text:
        return "Host unreachable — nothing is at this address"
    return str(reason)


def fetch_status(entry):
    """Live state of one printer. Never raises."""
    name, ip = entry
    out = {"name": name, "ip": ip, "reachable": False, "error": None,
           "state": None, "filename": None, "progress": None,
           "extruder_temp": None, "bed_temp": None, "hostname": None,
           "print_duration_min": None, "remaining_min": None}
    try:
        info = moonraker(ip, "/printer/info", STATUS_TIMEOUT)
        out["hostname"] = info.get("result", {}).get("hostname")

        q = ("/printer/objects/query?print_stats&virtual_sdcard"
             "&extruder&heater_bed")
        st = moonraker(ip, q, STATUS_TIMEOUT).get("result", {}).get("status", {})
        ps = st.get("print_stats", {})
        vs = st.get("virtual_sdcard", {})

        out["reachable"] = True
        out["state"] = ps.get("state")
        out["filename"] = ps.get("filename") or None
        progress = vs.get("progress")
        out["progress"] = round(progress * 100, 1) if isinstance(progress, (int, float)) else None
        pd = ps.get("print_duration")
        if isinstance(pd, (int, float)) and pd > 0:
            out["print_duration_min"] = round(pd / 60.0, 1)
            if progress and progress > 0.02:
                out["remaining_min"] = round((pd / progress - pd) / 60.0, 1)
        ex = st.get("extruder", {})
        bed = st.get("heater_bed", {})
        if isinstance(ex.get("temperature"), (int, float)):
            out["extruder_temp"] = round(ex["temperature"], 1)
        if isinstance(bed.get("temperature"), (int, float)):
            out["bed_temp"] = round(bed["temperature"], 1)
    except Exception as exc:
        out["error"] = describe_error(exc)
    return out


def fetch_all_jobs(entry):
    """Every job Moonraker still has for one printer. Never raises."""
    name, ip = entry
    jobs, start = [], 0
    try:
        for _ in range(HISTORY_MAX_PAGES):
            path = f"/server/history/list?limit={HISTORY_PAGE}&start={start}&order=asc"
            page = moonraker(ip, path, HISTORY_TIMEOUT).get("result", {}).get("jobs", [])
            if not page:
                break
            jobs.extend(page)
            if len(page) < HISTORY_PAGE:
                break
            start += HISTORY_PAGE
    except Exception as exc:
        return {"name": name, "ip": ip, "reachable": bool(jobs),
                "error": describe_error(exc), "jobs": jobs}
    return {"name": name, "ip": ip, "reachable": True, "error": None, "jobs": jobs}


def classify(status):
    if status == "completed":
        return "completed"
    if status == "cancelled":
        return "cancelled"
    if status in FAILED_STATUSES:
        return "failed"
    return None  # in_progress / interrupted / unknown -> not a finished outcome


def build_history():
    """Pull every job from every printer and flatten it for the browser."""
    printers = load_printers()
    with ThreadPoolExecutor(max_workers=max(4, len(printers))) as pool:
        results = list(pool.map(fetch_all_jobs, printers))

    rows, per_printer, unreachable = [], {}, []
    for res in results:
        name = res["name"]
        if not res["reachable"]:
            unreachable.append({"name": name, "ip": res["ip"], "error": res["error"]})
        stats = {"printer": name, "ip": res["ip"], "reachable": res["reachable"],
                 "error": res["error"], "completed": 0, "cancelled": 0, "failed": 0,
                 "wasted_min": 0.0, "productive_min": 0.0,
                 "filament_g": 0.0, "oldest": None, "newest": None}

        for job in res["jobs"]:
            outcome = classify(job.get("status", ""))
            if outcome is None:
                continue
            end = job.get("end_time") or job.get("start_time")
            if not end:
                continue
            pdur = float(job.get("print_duration") or 0.0)
            rows.append({
                "printer": name,
                "filename": job.get("filename") or "(sin nombre)",
                "status": outcome,
                "end": end,
                "print_min": round(pdur / 60.0, 2),
                "total_min": round(float(job.get("total_duration") or 0.0) / 60.0, 2),
                "filament_g": round(float(job.get("filament_used") or 0.0), 1),
            })
            stats[outcome] += 1
            if outcome == "completed":
                stats["productive_min"] += pdur / 60.0
            else:
                stats["wasted_min"] += pdur / 60.0
            stats["filament_g"] += float(job.get("filament_used") or 0.0)
            stats["oldest"] = end if stats["oldest"] is None else min(stats["oldest"], end)
            stats["newest"] = end if stats["newest"] is None else max(stats["newest"], end)

        stats["wasted_min"] = round(stats["wasted_min"], 1)
        stats["productive_min"] = round(stats["productive_min"], 1)
        stats["filament_g"] = round(stats["filament_g"], 1)
        per_printer[name] = stats

    rows.sort(key=lambda r: r["end"])
    return {
        "generated_at": time.time(),
        "jobs": rows,
        "per_printer": per_printer,
        "unreachable": unreachable,
        "printer_count": len(printers),
    }


def get_history(force=False):
    with _history_lock:
        fresh = (not force
                 and _history_cache["data"] is not None
                 and time.time() - _history_cache["at"] < HISTORY_TTL)
        if fresh:
            return _history_cache["data"]
        data = build_history()
        _history_cache.update(data=data, at=time.time())
        return data


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass  # the default log is noise; real errors still surface below

    # -- helpers ---------------------------------------------------------
    def _send(self, code, body, content_type):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # browser navigated away mid-response

    def _json(self, code, obj):
        self._send(code, json.dumps(obj), "application/json; charset=utf-8")

    # -- routes ----------------------------------------------------------
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        query = self.path.split("?", 1)[1] if "?" in self.path else ""

        if path in ("/", "/index.html"):
            try:
                self._send(200, INDEX_HTML.read_bytes(), "text/html; charset=utf-8")
            except OSError as exc:
                self._send(500, f"No se pudo leer index.html: {exc}", "text/plain; charset=utf-8")
            return

        if path == "/api/fleet":
            try:
                printers = load_printers()
            except InventoryError as exc:
                self._json(500, {"error": str(exc)})
                return
            with ThreadPoolExecutor(max_workers=max(4, len(printers))) as pool:
                statuses = list(pool.map(fetch_status, printers))

            # Anything down gets a repair attempt started in the background;
            # the page returns immediately and picks up the result on its next
            # poll (20 s), so nobody waits on it.
            for s in statuses:
                if not s["reachable"]:
                    maybe_autofix(s["name"], s["ip"])
                s["autofix"] = autofix_report(s["ip"])

            self._json(200, {"generated_at": time.time(), "printers": statuses,
                             "auto_fix_enabled": AUTO_FIX})
            return

        if path == "/api/history":
            try:
                data = get_history(force="force=1" in query)
            except InventoryError as exc:
                self._json(500, {"error": str(exc)})
                return
            self._json(200, data)
            return

        self._send(404, "No encontrado", "text/plain; charset=utf-8")

    def do_POST(self):
        if self.path == "/api/fix-moonraker":
            try:
                length = int(self.headers.get("Content-Length") or 0)
                ip = str(json.loads(self.rfile.read(length).decode("utf-8")).get("ip", "")).strip()
            except Exception as exc:
                self._json(400, {"error": f"Petición inválida: {exc}"})
                return

            # Only ever repair an address that is actually in the inventory —
            # the page is reachable by anyone on the shop LAN, so this must not
            # become a way to SSH into arbitrary hosts.
            try:
                known = {addr for _, addr in load_printers()}
            except InventoryError as exc:
                self._json(500, {"error": str(exc)})
                return
            if ip not in known:
                self._json(400, {"error": f"{ip} no está en inventory.ini. "
                                          f"Agrégala o corrige su IP primero."})
                return

            result = fix_moonraker(ip)
            if result.get("ok"):
                with _history_lock:
                    _history_cache.update(data=None, at=0.0)
            # A manual repair clears the automatic back-off: the operator has
            # presumably just fixed whatever made it give up.
            with _autofix_lock:
                st = autofix_state(ip)
                st["given_up"] = False
                st["failures"] = 0 if result.get("ok") else st["failures"]
            self._json(200, result)
            return

        if self.path != "/api/printer-ip":
            self._send(404, "No encontrado", "text/plain; charset=utf-8")
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            name = str(payload.get("name", "")).strip()
            ip = str(payload.get("ip", "")).strip()
        except Exception as exc:
            self._json(400, {"error": f"Petición inválida: {exc}"})
            return

        try:
            action = set_printer_ip(name, ip)
        except InventoryError as exc:
            self._json(400, {"error": str(exc)})
            return
        except OSError as exc:
            self._json(500, {"error": f"No se pudo escribir inventory.ini: {exc}"})
            return

        # The address changed, so any cached history is about the old machine.
        with _history_lock:
            _history_cache.update(data=None, at=0.0)

        status = fetch_status((name, ip))
        self._json(200, {"action": action, "name": name, "ip": ip, "status": status})


def lan_ip():
    """Best-guess LAN address, so the printed URL is one others can actually use."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("172.36.4.1", 1))  # no packets sent; just picks the route
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def main():
    ap = argparse.ArgumentParser(description="K1 Max fleet dashboard server.")
    ap.add_argument("--port", type=int, default=8420)
    ap.add_argument("--host", default="0.0.0.0",
                    help="0.0.0.0 (default) lets others on the LAN connect")
    ap.add_argument("--no-auto-fix", action="store_true",
                    help="No intentar levantar Moonraker solo cuando una impresora "
                         "deje de responder (por defecto sí lo intenta).")
    args = ap.parse_args()

    global AUTO_FIX
    AUTO_FIX = not args.no_auto_fix

    if not INDEX_HTML.exists():
        print(f"FATAL: falta {INDEX_HTML}", file=sys.stderr)
        sys.exit(1)

    try:
        printers = load_printers()
    except InventoryError as exc:
        print(f"FATAL: {exc}", file=sys.stderr)
        sys.exit(1)

    # If the chosen port is taken (another dashboard already running, or some
    # unrelated program), walk up to the next free one instead of dying with a
    # Python traceback — that stack trace is exactly what makes someone on the
    # shop floor give up.
    server = None
    port = args.port
    for offset in range(20):
        try:
            server = ThreadingHTTPServer((args.host, port), Handler)
            break
        except OSError as exc:
            if exc.errno not in (48, 98, 10048):  # EADDRINUSE on mac/linux/win
                print(f"FATAL: no se pudo abrir el puerto {port}: {exc}", file=sys.stderr)
                sys.exit(1)
            if offset == 0:
                print(f"  El puerto {port} está ocupado; buscando otro…", flush=True)
            port += 1
    if server is None:
        print(f"FATAL: no hay puertos libres entre {args.port} y {port}.", file=sys.stderr)
        sys.exit(1)
    if port != args.port:
        print(f"  Usando el puerto {port} en vez de {args.port}.", flush=True)

    args.port = port
    ip = lan_ip()

    # flush on every line: this banner carries the URL people need, and a
    # redirected or piped stdout is block-buffered, so without it the window
    # can sit blank and look like nothing started.
    lines = [
        "=" * 62,
        "  K1 Max Fleet Dashboard — Created by Arturo Rebolledo",
        "=" * 62,
        f"  Impresoras en inventory.ini : {len(printers)}",
        f"  Abre en esta computadora    : http://localhost:{args.port}",
        f"  Compartir en el taller      : http://{ip}:{args.port}",
        f"  Auto-reparar Moonraker      : {'SÍ' if AUTO_FIX else 'no'}"
        + ("" if AUTO_FIX else "  (--no-auto-fix)"),
    ]
    if AUTO_FIX and not ssh_key_path().exists():
        lines += [
            f"  AVISO: no hay llave SSH en {ssh_key_path()}.",
            "         El dashboard funciona, pero NO podrá levantar Moonraker",
            "         cuando se caiga. Ver INSTALAR.md, paso 5.",
        ]
    lines += ["  Ctrl+C para detener.", "=" * 62]
    for line in lines:
        print(line, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDetenido.")
        server.server_close()


if __name__ == "__main__":
    main()
