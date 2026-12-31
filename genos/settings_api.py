"""Gen Settings: volume, brightness, Wi-Fi, open at login, about and diagnostics."""
import filecmp
import glob
import os
import re
import shutil
import subprocess
import sys
import time

import files_api
import labwc_setup
import session
import terminal
import touch_guard

HERE = os.path.dirname(os.path.abspath(__file__))
try:
    with open(os.path.join(HERE, "VERSION")) as fh:
        VERSION = fh.read().strip()
except OSError:
    VERSION = "dev"

IS_LINUX = sys.platform.startswith("linux")
HOME = os.path.expanduser("~")
AUTOSTART = os.path.join(HOME, ".config", "autostart", "genos.desktop")
MENU_ENTRY = os.path.join(HOME, ".local", "share", "applications", "genos.desktop")


def _run(cmd, timeout=8):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=session.session_env())
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)


# ---------------------------------------------------------------- sound

def volume():
    if shutil.which("wpctl"):
        code, out = _run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
        m = re.search(r"Volume:\s*([\d.]+)", out)
        if code == 0 and m:
            return {"available": True, "level": round(float(m.group(1)) * 100), "muted": "MUTED" in out}
    if shutil.which("amixer"):
        code, out = _run(["amixer", "sget", "Master"])
        m = re.search(r"\[(\d+)%\](?:.*\[(on|off)\])?", out)
        if code == 0 and m:
            return {"available": True, "level": int(m.group(1)), "muted": m.group(2) == "off"}
    return {"available": False}


def set_volume(level, muted):
    level = max(0, min(100, int(level)))
    if shutil.which("wpctl"):
        _run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{level / 100:.2f}"])
        _run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1" if muted else "0"])
        return True, ""
    if shutil.which("amixer"):
        _run(["amixer", "-q", "sset", "Master", f"{level}%", "mute" if muted else "unmute"])
        return True, ""
    return False, "No sound control found"


# ---------------------------------------------------------------- brightness

def _backlight():
    for d in sorted(glob.glob("/sys/class/backlight/*")):
        return d
    return None


def brightness():
    d = _backlight()
    if not d:
        return {"available": False}
    try:
        with open(os.path.join(d, "brightness")) as fh:
            cur = int(fh.read())
        with open(os.path.join(d, "max_brightness")) as fh:
            mx = int(fh.read()) or 1
    except (OSError, ValueError):
        return {"available": False}
    return {"available": True, "level": round(cur * 100 / mx),
            "writable": os.access(os.path.join(d, "brightness"), os.W_OK)}


def set_brightness(level):
    d = _backlight()
    if not d:
        return False, "No screen brightness control"
    try:
        with open(os.path.join(d, "max_brightness")) as fh:
            mx = int(fh.read())
        value = max(1, round(mx * max(5, min(100, int(level))) / 100))
        with open(os.path.join(d, "brightness"), "w") as fh:
            fh.write(str(value))
        return True, ""
    except PermissionError:
        return False, "Brightness needs permission on this Pi"
    except (OSError, ValueError) as exc:
        return False, str(exc)


# ---------------------------------------------------------------- wi-fi

def _split_nmcli(line):
    # nmcli -t escapes ':' inside values as '\:'
    return [p.replace("\\:", ":") for p in re.split(r"(?<!\\):", line)]


def wifi_list():
    if not shutil.which("nmcli"):
        return {"available": False, "networks": []}
    # A switched-off radio lists nothing, which looked like "no networks around".
    code, radio = _run(["nmcli", "-t", "-f", "WIFI", "general"], timeout=5)
    if code == 0 and radio.strip() == "disabled":
        return {"available": True, "off": True, "networks": [], "message": "Wi-Fi is turned off."}
    code, out = _run(["nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan", "auto"], timeout=15)
    if code != 0:
        return {"available": True, "networks": [], "message": out.strip()[:200]}
    best = {}
    for line in out.splitlines():
        parts = _split_nmcli(line)
        if len(parts) < 4 or not parts[1]:
            continue
        net = {"ssid": parts[1], "signal": int(parts[2] or 0), "secure": parts[3] not in ("", "--"), "active": parts[0] == "*"}
        old = best.get(net["ssid"])
        if not old or net["active"] or (net["signal"] > old["signal"] and not old["active"]):
            best[net["ssid"]] = net
    nets = sorted(best.values(), key=lambda n: (not n["active"], -n["signal"]))
    return {"available": True, "networks": nets[:20]}


def wifi_radio(on):
    """Turn the Wi-Fi radio on or off (NetworkManager lets the desktop user do this)."""
    if not shutil.which("nmcli"):
        return False, "NetworkManager not found"
    code, out = _run(["nmcli", "radio", "wifi", "on" if on else "off"], timeout=10)
    if code != 0:
        return False, out.strip()[:160] or "Couldn't change Wi-Fi"
    return True, "Wi-Fi is on" if on else "Wi-Fi is off"


def wifi_connect(ssid, password):
    if not shutil.which("nmcli"):
        return False, "Wi-Fi control (nmcli) is not installed"
    if not ssid or len(ssid) > 64:
        return False, "Pick a network"
    cmd = ["nmcli", "device", "wifi", "connect", ssid]
    if password:
        cmd += ["password", password]
    code, out = _run(cmd, timeout=45)
    if code == 0:
        return True, f"Connected to {ssid}"
    msg = out.strip().splitlines()[-1] if out.strip() else "Couldn't connect"
    if "Secrets were required" in out or "802-11-wireless-security" in out:
        msg = "Wrong password"
    return False, msg[:160]


# ---------------------------------------------------------------- open at login

def autostart_on():
    return os.path.exists(AUTOSTART)


def set_autostart(on):
    if on:
        if not os.path.exists(MENU_ENTRY):
            return False, "Gen OS isn't installed for this user (run install.sh)"
        os.makedirs(os.path.dirname(AUTOSTART), exist_ok=True)
        shutil.copyfile(MENU_ENTRY, AUTOSTART)
    elif os.path.exists(AUTOSTART):
        os.remove(AUTOSTART)
    return True, ""


# ---------------------------------------------------------------- touch

def touch():
    """Whether the touchscreen sends real touch or works like a mouse (labwc)."""
    if not IS_LINUX:
        return {"available": False, "real": False, "notice": False}
    return labwc_setup.touch_status()


GUARD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "touch_guard.py")
# Raspberry Pi OS names a USB touchscreen in rc.xml like "QDtech MPI1001 (USB 1-1)".
_USB_NAME = re.compile(r"\(USB [0-9.-]+\)$")


def guard():
    """USB touchscreens present now, the ones the touchscreen guard (an
    optional system service: touch_guard.py) watches, and what it last did."""
    if not IS_LINUX:
        return {"present": [], "known": [], "installed": False, "active": False,
                "outdated": False, "last": None}
    state = touch_guard.load_state()
    on = touch_guard.installed()
    return {"present": sorted(s["name"] for s in touch_guard.touchscreens().values()),
            "known": sorted(state.get("screens", {})),
            "installed": on, "active": on and touch_guard.active(),
            "outdated": on and not _same_file(GUARD, touch_guard.LIB),
            "last": (state.get("events") or [None])[-1]}


def _same_file(a, b):
    try:
        return filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


# ---------------------------------------------------------------- about

def _os_name():
    try:
        with open("/etc/os-release") as fh:
            for line in fh:
                if line.startswith("PRETTY_NAME="):
                    return line.split("=", 1)[1].strip().strip('"')
    except OSError:
        pass
    import platform
    return f"{platform.system()} {platform.release()}"


def _uptime():
    try:
        with open("/proc/uptime") as fh:
            return int(float(fh.read().split()[0]))
    except OSError:
        return None


def info():
    from server import stats  # avoid a circular import at load time
    return {
        "version": VERSION, "os": _os_name(), "uptime": _uptime(),
        "autostart": autostart_on(), "volume": volume(), "brightness": brightness(),
        "touch": touch(),
        "wifi": shutil.which("nmcli") is not None, "stats": stats(),
    }


def diagnostics():
    checks = []

    def add(name, ok, detail=""):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    add("Gen OS service", True, f"version {VERSION}")
    env = session.session_env()
    shown = env.get("WAYLAND_DISPLAY") or env.get("DISPLAY")
    add("Screen session", session.has_display(),
        ("can open windows" if shown or not IS_LINUX else "no WAYLAND_DISPLAY or DISPLAY found: log in to the desktop"))
    b = session.find_browser()
    add("Web browser", b or not IS_LINUX, os.path.basename(b) if b else "not installed: sudo apt install chromium-browser")
    add("Open files", shutil.which("xdg-open") or not IS_LINUX, "xdg-open" if shutil.which("xdg-open") else "xdg-open missing: sudo apt install xdg-utils")
    try:
        n = len(files_api.listing("")["items"])
        add("Files", True, f"{n} items in your home folder")
    except Exception as exc:  # noqa: BLE001 - shown to the user
        add("Files", False, str(exc)[:160])
    try:
        sid = terminal.start()
        sess = terminal.get(sid)
        data, _, alive = sess.read(0, timeout=3)
        terminal.close(sid)
        add("Terminal", alive or data, "shell started" if data else "shell started, no prompt yet")
    except Exception as exc:  # noqa: BLE001
        add("Terminal", False, str(exc)[:160])
    add("Trash", shutil.which("gio") or shutil.which("trash-put") or not IS_LINUX,
        "gio" if shutil.which("gio") else "no Trash tool: Move to Trash won't work")
    add("Sound control", volume()["available"] or not IS_LINUX, "wpctl/amixer" if volume()["available"] else "no wpctl or amixer")
    add("Wi-Fi control", shutil.which("nmcli") or not IS_LINUX, "nmcli" if shutil.which("nmcli") else "NetworkManager not found")
    t = touch()
    if t["available"]:
        add("Touch screen", True, "real touch" if t["real"] else
            "works like a mouse, so a swipe selects text in apps: Settings > Keyboard & touch")
    g = guard()
    usb_lines = [n for n in labwc_setup.screen_names() if _USB_NAME.search(n)] if IS_LINUX else []
    if g["present"] or g["known"] or usb_lines:
        add("Touchscreen on USB", g["present"],
            ", ".join(g["present"]) if g["present"] else
            "not found. If it is plugged in, it has stopped answering: unplug its USB cable "
            "for a few seconds and plug it back in")
        if g["installed"]:
            if not g["active"]:
                detail = ("installed but not running: sudo systemctl start genos-touch-guard; "
                          "see journalctl -u genos-touch-guard")
            elif not g["known"]:
                detail = "on, but it hasn't seen a touchscreen working yet: unplug the touchscreen and plug it back in once"
            else:
                detail = "on"
            if g["outdated"]:
                detail += "; a newer guard came with this update: sudo python3 %s install" % GUARD
            if g["last"]:
                detail += "; last: %s, %s" % (g["last"].get("what", ""),
                                              time.strftime("%b %d %H:%M", time.localtime(g["last"].get("time", 0))))
            add("Touchscreen guard", g["active"] and not g["outdated"], detail)
        else:
            add("Touchscreen guard", True, "off. To bring the touchscreen back by itself when it stops "
                "answering on USB: sudo python3 %s install" % GUARD)
    last = session.last_failure()
    if last:
        add("Last app error", False, last)
    return checks


def handle(path, body):
    try:
        if path == "/api/settings/volume":
            return set_volume(body.get("level", 50), bool(body.get("muted")))
        if path == "/api/settings/brightness":
            return set_brightness(body.get("level", 100))
        if path == "/api/settings/autostart":
            return set_autostart(bool(body.get("on")))
        if path == "/api/settings/touch":
            if not IS_LINUX:
                return False, "That only works on the Pi"
            return labwc_setup.set_touch_mode(bool(body.get("real")))
        if path == "/api/settings/touch-notice":
            return labwc_setup.touch_notice_seen() if IS_LINUX else (True, "")
        if path == "/api/wifi/radio":
            return wifi_radio(bool(body.get("on")))
        if path == "/api/wifi/connect":
            return wifi_connect(str(body.get("ssid", "")), str(body.get("password", "")))
    except (OSError, ValueError, TypeError) as exc:
        return False, str(exc)[:160]
    return False, "Unknown setting"
