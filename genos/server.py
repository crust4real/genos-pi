#!/usr/bin/env python3
"""Gen OS shell server for Raspberry Pi OS.

Serves the web interface and a small local API: installed apps (from .desktop
files), launching them, system stats, saving photos and power actions.
Standard library only. Listens on localhost only, so nothing else on the
network can launch apps or read stats.
"""
import argparse
import configparser
import ctypes
import glob
import json
import os
import platform
import shlex
import shutil
import subprocess
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import files_api
import session
import settings_api
import terminal
import update_api
import web_api
import windows

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
HOME = os.path.expanduser("~")
PHOTO_DIR = os.path.join(HOME, "Pictures", "GenOS")
MAX_PHOTO_BYTES = 40 * 1024 * 1024
IS_LINUX = sys.platform.startswith("linux")

APP_DIRS = [
    "/usr/share/applications",
    "/usr/local/share/applications",
    "/var/lib/flatpak/exports/share/applications",
    os.path.join(HOME, ".local/share/flatpak/exports/share/applications"),
    os.path.join(HOME, ".local/share/applications"),
]
ICON_BASES = [os.path.join(HOME, ".local/share/icons"), os.path.join(HOME, ".icons"), "/usr/share/icons"]
ICON_THEMES = ["PiXflat", "PiXnoir", "hicolor", "Adwaita", "gnome", "elementary"]
ICON_SIZES = ["scalable", "512x512", "256x256", "128x128", "96x96", "64x64", "48x48", "32x32"]
ICON_KINDS = ["apps", "places", "devices", "mimetypes", "categories"]

# Dock slots: first installed match wins.
DOCK_CANDIDATES = {
    "browser": ["chromium.desktop", "chromium-browser.desktop", "firefox-esr.desktop", "firefox.desktop"],
    "files": ["pcmanfm.desktop", "pcmanfm-qt.desktop", "org.gnome.Nautilus.desktop", "thunar.desktop", "nemo.desktop"],
    "terminal": ["lxterminal.desktop", "foot.desktop", "xfce4-terminal.desktop", "org.gnome.Terminal.desktop", "kitty.desktop"],
}

KIOSK_MARKER = os.path.join(".config", "genos", "kiosk")


# ---------------------------------------------------------------- apps

_apps_cache = {"time": 0.0, "apps": {}}


def _read_desktop(path):
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.optionxform = str
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            cp.read_file(fh)
    except (OSError, configparser.Error):
        return None
    if "Desktop Entry" not in cp:
        return None
    e = cp["Desktop Entry"]
    if e.get("Type", "Application") != "Application":
        return None
    if e.get("NoDisplay", "false").lower() == "true" or e.get("Hidden", "false").lower() == "true":
        return None
    if not e.get("Exec") or not e.get("Name"):
        return None
    try_exec = e.get("TryExec")
    if try_exec and not (os.path.isabs(try_exec) and os.path.exists(try_exec)) and not shutil.which(try_exec):
        return None
    return {
        "name": e.get("Name"),
        "exec": e.get("Exec"),
        "icon": e.get("Icon", ""),
        "terminal": e.get("Terminal", "false").lower() == "true",
        "path": path,
    }


def load_apps(force=False):
    if not force and time.time() - _apps_cache["time"] < 30:
        return _apps_cache["apps"]
    apps = {}
    for d in APP_DIRS:  # later dirs (user's own) override system entries
        for path in sorted(glob.glob(os.path.join(d, "*.desktop"))):
            app_id = os.path.basename(path)
            if app_id == "genos.desktop":
                continue
            entry = _read_desktop(path)
            if entry:
                apps[app_id] = entry
            elif app_id in apps:
                del apps[app_id]  # user entry hides a system one
    _apps_cache.update(time=time.time(), apps=apps)
    return apps


_icon_cache = {}


def find_icon(name):
    if not name:
        return None
    if name in _icon_cache:
        return _icon_cache[name]
    found = None
    if os.path.isabs(name):
        found = name if os.path.isfile(name) else None
    else:
        for base in ICON_BASES:
            for theme in ICON_THEMES:
                for size in ICON_SIZES:
                    for kind in ICON_KINDS:
                        for ext in ("svg", "png"):
                            p = os.path.join(base, theme, size, kind, f"{name}.{ext}")
                            if os.path.isfile(p):
                                found = p
                                break
                        if found:
                            break
                    if found:
                        break
                if found:
                    break
            if found:
                break
        if not found:
            for ext in ("svg", "png"):
                p = f"/usr/share/pixmaps/{name}.{ext}"
                if os.path.isfile(p):
                    found = p
                    break
    if found and not found.lower().endswith((".svg", ".png")):
        found = None  # .xpm etc. cannot be shown by the browser
    _icon_cache[name] = found
    return found


def _command_for(entry):
    parts = []
    for tok in shlex.split(entry["exec"]):
        if len(tok) == 2 and tok[0] == "%":
            continue  # %f %U %i %c %k ... field codes: nothing to pass
        parts.append(tok.replace("%%", "%"))
    if entry["terminal"]:
        term = shutil.which("x-terminal-emulator") or shutil.which("lxterminal") or shutil.which("foot")
        if term:
            parts = [term, "-e"] + parts
    return parts


def _android_window(entry):
    """For an Android app (Waydroid), the app_id pattern of its window."""
    try:
        parts = shlex.split(entry["exec"])
    except ValueError:
        return None
    if not parts or os.path.basename(parts[0]) != "waydroid":
        return None
    if parts[1:3] == ["app", "launch"] and len(parts) > 3:
        return "waydroid." + glob.escape(parts[3])   # one window per app, named after it
    return "waydroid*"                               # full Android screen, intents


# Android apps being opened and not showing a window yet: pattern -> (give up
# at, token). A repeat tap meanwhile waits for that launch instead of
# starting the app a second time (Waydroid would add an empty window).
_opening = {}
_opening_lock = threading.Lock()
OPENING_MAX = 250.0


def _release(pattern, token):
    with _opening_lock:
        if _opening.get(pattern) is token:
            del _opening[pattern]


def _bring_forward_new(pattern, watch, token):
    """Waydroid doesn't always put a new Android window in front of the
    fullscreen launcher. Wait for the app's new window (up to 4 minutes, as
    Android may still be starting), let it finish opening (a splash window
    comes first), then bring it forward."""
    def run():
        try:
            watch.bring_forward_new(pattern, on_seen=lambda: _release(pattern, token))
        finally:
            _release(pattern, token)
    threading.Thread(target=run, name="genos-bring-forward", daemon=True).start()


def launch(app_id):
    entry = load_apps().get(app_id)
    if not entry:
        return False, "Unknown app"
    android = _android_window(entry) if IS_LINUX else None
    # An Android app that already has a window is still running (closing its
    # window ends it). Show that window: launching it again would only make
    # Waydroid add an empty window on top of the real one.
    if android and not android.endswith("*") and windows.bring_forward(android):
        session.opened(entry["name"])
        return True, entry["name"]
    try:
        cmd = ["gtk-launch", app_id] if shutil.which("gtk-launch") else _command_for(entry)
    except ValueError:
        return False, "This app's menu entry is broken (its Exec line doesn't parse)"
    if not cmd:
        return False, "This app's menu entry is broken (its Exec line has no command)"
    token = watch = None
    if android:
        with _opening_lock:
            held = _opening.get(android)
            if held and held[0] > time.monotonic():
                return True, entry["name"]       # still opening from the last tap
            token = (time.monotonic() + OPENING_MAX, object())
            _opening[android] = token
        watch = windows.watch()                  # the windows open before the launch
        if watch is None:
            _release(android, token)
    ok, msg = session.spawn(cmd, label=entry["name"])
    if watch:
        if ok:
            _bring_forward_new(android, watch, token)
        else:
            watch.close()
            _release(android, token)
    return ok, entry["name"] if ok else msg


# ---------------------------------------------------------------- stats

_last_cpu = {"idle": None, "total": None}


def _cpu_percent():
    if not IS_LINUX:
        return None
    try:
        with open("/proc/stat") as fh:
            vals = [int(v) for v in fh.readline().split()[1:]]
    except OSError:
        return None
    idle, total = vals[3] + vals[4], sum(vals)
    prev_idle, prev_total = _last_cpu["idle"], _last_cpu["total"]
    _last_cpu.update(idle=idle, total=total)
    if prev_total is None or total == prev_total:
        load = os.getloadavg()[0] / (os.cpu_count() or 1)
        return round(min(load, 1.0) * 100)
    return round(100 * (1 - (idle - prev_idle) / (total - prev_total)))


def _memory():
    if IS_LINUX:
        info = {}
        with open("/proc/meminfo") as fh:
            for line in fh:
                k, v = line.split(":", 1)
                info[k] = int(v.split()[0]) * 1024
        total, avail = info.get("MemTotal", 0), info.get("MemAvailable", 0)
        return total - avail, total
    if sys.platform == "win32":  # lets the UI be previewed on a PC
        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("a", ctypes.c_ulonglong), ("b", ctypes.c_ulonglong),
                        ("c", ctypes.c_ulonglong), ("d", ctypes.c_ulonglong), ("e", ctypes.c_ulonglong)]
        ms = MS()
        ms.dwLength = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
        return ms.ullTotalPhys - ms.ullAvailPhys, ms.ullTotalPhys
    return 0, 0


def _temperature():
    for p in sorted(glob.glob("/sys/class/thermal/thermal_zone*/temp")):
        try:
            with open(p) as fh:
                return round(int(fh.read().strip()) / 1000, 1)
        except (OSError, ValueError):
            continue
    return None


def _battery():
    for d in glob.glob("/sys/class/power_supply/*"):
        try:
            with open(os.path.join(d, "type")) as fh:
                if fh.read().strip() != "Battery":
                    continue
            with open(os.path.join(d, "capacity")) as fh:
                pct = int(fh.read().strip())
            status = ""
            if os.path.exists(os.path.join(d, "status")):
                with open(os.path.join(d, "status")) as fh:
                    status = fh.read().strip()
            return {"percent": pct, "charging": status in ("Charging", "Full")}
        except (OSError, ValueError):
            continue
    return None  # a bare Pi 5 has no battery


def _model():
    try:
        with open("/proc/device-tree/model") as fh:
            return fh.read().strip("\x00\n ")
    except OSError:
        return platform.node() and platform.system()


def stats():
    used, total = _memory()
    disk = shutil.disk_usage(HOME)
    return {
        "cpu": _cpu_percent(),
        "ramUsed": used, "ramTotal": total,
        "diskFree": disk.free, "diskTotal": disk.total,
        "temperature": _temperature(),
        "battery": _battery(),
        "model": _model(),
        "linux": IS_LINUX,
    }


# ---------------------------------------------------------------- power

def power(action):
    if action == "exit":
        # Close only the Gen OS kiosk window (its own Chromium profile).
        if IS_LINUX:
            subprocess.run(["pkill", "-f", KIOSK_MARKER], check=False)
        session.forget_failure()
        return True
    if action in ("reboot", "poweroff") and IS_LINUX and shutil.which("systemctl"):
        subprocess.Popen(["systemctl", action], start_new_session=True)
        return True
    return False


# ---------------------------------------------------------------- browser

def browse(url):
    """Open a web page in the Pi's normal browser (a separate window)."""
    if not url.startswith(("http://", "https://")) or any(c in url for c in "\r\n\x00"):
        return False, "Not a web address"
    if not IS_LINUX:
        import webbrowser
        return webbrowser.open(url), ""
    if not session.has_display():
        return False, "No screen session found for opening windows"
    browser = session.find_browser()
    if browser:
        # The normal browser profile, as its own window above Gen OS.
        return session.spawn([browser, "--new-window", url], wait=2.5, label="Web browser")
    if shutil.which("xdg-open"):
        return session.spawn(["xdg-open", url], label="Web browser")
    return False, "No web browser is installed (sudo apt install chromium-browser)"


# ---------------------------------------------------------------- http

class Handler(SimpleHTTPRequestHandler):
    server_version = "GenOS"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEB_DIR, **kwargs)

    def log_message(self, fmt, *args):
        pass

    def _host_ok(self):
        # Blocks DNS-rebinding: only accept our own localhost names.
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return host in ("localhost", "127.0.0.1", "[::1]")

    def _api_ok(self):
        # A custom header forces a CORS preflight, which this server never
        # approves, so other websites cannot call the API.
        return self._host_ok() and self.headers.get("X-GenOS") == "1"

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def do_GET(self):
        if not self._host_ok():
            return self.send_error(403)
        path = urlparse(self.path).path
        if path.startswith("/api/icon/"):
            return self._icon(unquote(path[len("/api/icon/"):]))
        if path.startswith("/api/"):
            if not self._api_ok():
                return self.send_error(403)
            if path == "/api/ping":
                return self._json({"ok": True, "version": settings_api.VERSION})
            if path == "/api/settings":
                return self._json(settings_api.info())
            if path == "/api/settings/touch":
                return self._json(settings_api.touch())
            if path == "/api/wifi":
                return self._json(settings_api.wifi_list())
            if path == "/api/diagnostics":
                return self._json({"checks": settings_api.diagnostics()})
            if path == "/api/stats":
                return self._json(stats())
            if path == "/api/apps":
                apps = load_apps()
                items = [{"id": k, "name": v["name"], "icon": bool(find_icon(v["icon"]))} for k, v in apps.items()]
                items.sort(key=lambda a: a["name"].lower())
                dock = {slot: next((c for c in cands if c in apps), None) for slot, cands in DOCK_CANDIDATES.items()}
                return self._json({"apps": items, "dock": dock})
            query = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            try:
                if path == "/api/files":
                    return self._json(files_api.listing(query.get("path", ""), query.get("hidden") == "1"))
                if path == "/api/file":
                    data, ctype = files_api.read_file(query.get("path", ""))
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    self.wfile.write(data)
                    return
            except files_api.Outside:
                return self._json({"ok": False, "message": "Only your home folder is available"}, 403)
            except (OSError, FileNotFoundError):
                return self._json({"ok": False, "message": "Not found"}, 404)
            if path == "/api/update":
                return self._json(update_api.check(query.get("force") == "1"))
            if path == "/api/search":
                try:
                    return self._json(web_api.search(query.get("q", "")))
                except ConnectionError as exc:
                    return self._json({"ok": False, "message": str(exc)}, 502)
            if path == "/api/read":
                try:
                    return self._json(web_api.read(query.get("url", "")))
                except ValueError as exc:
                    return self._json({"ok": False, "message": str(exc)}, 400)
                except Exception as exc:  # noqa: BLE001 - network errors of every kind
                    reason = getattr(exc, "reason", None) or getattr(exc, "code", None) or exc.__class__.__name__
                    return self._json({"ok": False, "message": f"Couldn't load the page ({reason})"}, 502)
            if path == "/api/term/read":
                sess = terminal.get(query.get("id", ""))
                if not sess:
                    return self._json({"ok": False, "alive": False, "message": "Session ended"}, 404)
                data, offset, alive = sess.read(int(query.get("offset", "0") or 0))
                return self._json({"ok": True, "data": data.decode("utf-8", "replace"), "offset": offset, "alive": alive})
            return self.send_error(404)
        return super().do_GET()

    def _icon(self, app_id):
        entry = load_apps().get(app_id)
        path = find_icon(entry["icon"]) if entry else None
        if not path:
            return self.send_error(404)
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", "image/svg+xml" if path.endswith(".svg") else "image/png")
        self.send_header("Cache-Control", "max-age=3600")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if not self._api_ok():
            return self.send_error(403)
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        if path == "/api/photo":
            if length <= 0 or length > MAX_PHOTO_BYTES:
                return self._json({"ok": False, "error": "Bad size"}, 400)
            data = self.rfile.read(length)
            if not data.startswith(b"\xff\xd8"):
                return self._json({"ok": False, "error": "Not a JPEG"}, 400)
            os.makedirs(PHOTO_DIR, exist_ok=True)
            name = time.strftime("GenOS_%Y%m%d_%H%M%S.jpg")
            with open(os.path.join(PHOTO_DIR, name), "wb") as fh:
                fh.write(data)
            return self._json({"ok": True, "file": f"Pictures/GenOS/{name}"})
        body = json.loads(self.rfile.read(length) or b"{}") if 0 < length < 65536 else {}
        if path == "/api/launch":
            ok, msg = launch(str(body.get("id", "")))
            return self._json({"ok": ok, "message": msg}, 200 if ok else 400)
        if path == "/api/power":
            return self._json({"ok": power(str(body.get("action", "")))})
        if path == "/api/update/install":
            ok, msg = update_api.install()
            return self._json({"ok": ok, "message": msg}, 200 if ok else 400)
        if path == "/api/browse":
            ok, msg = browse(str(body.get("url", "")))
            return self._json({"ok": ok, "message": msg}, 200 if ok else 400)
        if path.startswith("/api/settings/") or path.startswith("/api/wifi/"):
            ok, msg = settings_api.handle(path, body)
            return self._json({"ok": ok, "message": msg}, 200 if ok else 400)
        if path.startswith("/api/term/"):
            if path == "/api/term/start":
                try:
                    return self._json({"ok": True, "id": terminal.start()})
                except OSError as exc:
                    return self._json({"ok": False, "message": str(exc)}, 500)
            sess = terminal.get(str(body.get("id", "")))
            if path == "/api/term/close":
                terminal.close(str(body.get("id", "")))
                return self._json({"ok": True})
            if not sess or not sess.alive:
                return self._json({"ok": False, "message": "Session ended"}, 404)
            if path == "/api/term/write":
                sess.write(str(body.get("data", "")).encode())
                return self._json({"ok": True})
        try:
            rel = str(body.get("path", ""))
            if path == "/api/open":
                ok, msg = files_api.open_file(rel)
                return self._json({"ok": ok, "message": msg}, 200 if ok else 400)
            if path == "/api/files/mkdir":
                return self._json({"ok": files_api.make_folder(rel, str(body.get("name", "")))})
            if path == "/api/files/rename":
                return self._json({"ok": files_api.rename(rel, str(body.get("name", "")))})
            if path == "/api/files/trash":
                return self._json({"ok": files_api.trash(rel)})
        except files_api.Outside:
            return self._json({"ok": False, "message": "Only your home folder is available"}, 403)
        except (OSError, ValueError) as exc:
            return self._json({"ok": False, "message": str(exc)}, 400)
        return self.send_error(404)


def main():
    ap = argparse.ArgumentParser(description="Gen OS shell server")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Gen OS on http://localhost:{args.port}/", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
