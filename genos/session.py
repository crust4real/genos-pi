"""Start desktop programs so their windows appear on the Pi's screen.

The server may have been started without the graphical session's variables
(for example by an older systemd service or over SSH). Windows then can't
open. This module fills in WAYLAND_DISPLAY / DISPLAY / XDG_RUNTIME_DIR from
the running session when they're missing, and reports real errors.
"""
import glob
import os
import shutil
import subprocess
import sys
import time

IS_LINUX = sys.platform.startswith("linux")
LOG = os.path.join(os.path.expanduser("~"), ".cache", "genos-apps.log")


def session_env():
    env = dict(os.environ)
    if not IS_LINUX:
        return env
    runtime = env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    if os.path.isdir(runtime):
        env["XDG_RUNTIME_DIR"] = runtime
        if not env.get("WAYLAND_DISPLAY"):
            socks = sorted(p for p in glob.glob(os.path.join(runtime, "wayland-*")) if not p.endswith(".lock"))
            if socks:
                env["WAYLAND_DISPLAY"] = os.path.basename(socks[0])
        if not env.get("DBUS_SESSION_BUS_ADDRESS") and os.path.exists(os.path.join(runtime, "bus")):
            env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={runtime}/bus"
    if not env.get("DISPLAY") and glob.glob("/tmp/.X11-unix/X*"):
        env["DISPLAY"] = ":" + sorted(glob.glob("/tmp/.X11-unix/X*"))[0].rsplit("X", 1)[1]
    if not env.get("XAUTHORITY") and os.path.exists(os.path.expanduser("~/.Xauthority")):
        env["XAUTHORITY"] = os.path.expanduser("~/.Xauthority")
    return env


def has_display():
    env = session_env()
    return bool(env.get("WAYLAND_DISPLAY") or env.get("DISPLAY")) or not IS_LINUX


def spawn(cmd, wait=1.2):
    """Start cmd detached. Returns (ok, message); catches programs that die at once."""
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    try:
        with open(LOG, "ab") as log:
            log.write(f"\n[{time.strftime('%H:%M:%S')}] {' '.join(cmd)}\n".encode())
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                    start_new_session=True, cwd=os.path.expanduser("~"), env=session_env())
    except OSError as exc:
        return False, str(exc)
    deadline = time.time() + wait
    while time.time() < deadline:
        code = proc.poll()
        if code is not None:
            if code == 0:
                return True, ""
            return False, last_error() or f"exited with code {code}"
        time.sleep(0.1)
    return True, ""  # still running: a window is opening


def last_error():
    try:
        with open(LOG, "rb") as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - 2000))
            lines = [l for l in fh.read().decode("utf-8", "replace").splitlines() if l.strip() and not l.startswith("[")]
        return lines[-1][:200] if lines else ""
    except OSError:
        return ""


def find_browser():
    for name in ("chromium", "chromium-browser", "firefox-esr", "firefox"):
        path = shutil.which(name)
        if path:
            return path
    return None
