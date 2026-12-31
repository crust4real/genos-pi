"""Start desktop programs so their windows appear on the Pi's screen.

The server may have been started without the graphical session's variables
(for example by an older systemd service or over SSH). Windows then can't
open. This module fills in WAYLAND_DISPLAY / DISPLAY / XDG_RUNTIME_DIR from
the running session when they're missing, and reports real errors.
"""
import glob
import itertools
import os
import re
import shutil
import subprocess
import sys
import time

IS_LINUX = sys.platform.startswith("linux")
LOG_DIR = os.path.join(os.path.expanduser("~"), ".cache", "genos-apps")  # one file per launch
KEEP_LOGS = 30
ERRORISH = re.compile(r"error|fail|fatal|cannot|can't|could not|couldn't|unable|invalid|not found|no such|denied|refused|missing", re.I)
NOISE = re.compile(r"Gtk-Message|canberra-gtk-module|-WARNING \*\*", re.I)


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
        # Without it Chromium (and Qt) pick X11 even on a Wayland desktop, and
        # touch then goes through Xwayland. An SSH login says "tty"; an
        # explicit "x11" is left alone.
        wl = env.get("WAYLAND_DISPLAY", "")
        if wl and env.get("XDG_SESSION_TYPE", "") in ("", "tty", "unspecified") \
                and os.path.exists(os.path.join(runtime, wl)):
            env["XDG_SESSION_TYPE"] = "wayland"
    if not env.get("DISPLAY") and glob.glob("/tmp/.X11-unix/X*"):
        env["DISPLAY"] = ":" + sorted(glob.glob("/tmp/.X11-unix/X*"))[0].rsplit("X", 1)[1]
    if not env.get("XAUTHORITY") and os.path.exists(os.path.expanduser("~/.Xauthority")):
        env["XAUTHORITY"] = os.path.expanduser("~/.Xauthority")
    return env


def has_display():
    env = session_env()
    return bool(env.get("WAYLAND_DISPLAY") or env.get("DISPLAY")) or not IS_LINUX


# The newest launch that failed, as (label, epoch seconds, message). Programs
# print plenty when they work too (Chromium says "Opening in existing browser
# session." when it hands a link to an open window), so only a launch that really
# failed is kept. It lasts until Gen OS is closed or the server restarts (a reboot
# or an update), and a later successful launch of the same app clears it.
_failure = None
_counter = itertools.count(1)


def _new_log(label):
    """A fresh output file for one launch. Only the newest KEEP_LOGS are kept."""
    os.makedirs(LOG_DIR, exist_ok=True)
    old = sorted(glob.glob(os.path.join(LOG_DIR, "*.log")))
    for path in old[:max(0, len(old) - KEEP_LOGS + 1)]:
        try:
            os.remove(path)  # an app still writing to it keeps its open file
        except OSError:
            pass
    safe = re.sub(r"[^A-Za-z0-9._-]+", "-", label).strip("-")[:40] or "app"
    return os.path.join(LOG_DIR, f"{time.strftime('%Y%m%d-%H%M%S')}-{next(_counter):04d}-{safe}.log")


def spawn(cmd, wait=1.2, label=None):
    """Start cmd detached. Returns (ok, message); catches programs that die at once.

    label names what is being opened (an app or a file) for Diagnostics; it
    defaults to the program, which says little for wrappers like gtk-launch."""
    global _failure
    label = label or (os.path.basename(cmd[0]) if cmd else "?")
    # Each launch gets its own file, so a failure is never blamed on another app
    # that happens to be printing at the same moment. The log is a nicety: a full
    # disk or an unwritable ~/.cache must not stop apps opening.
    path, start, log = None, 0, None
    try:
        path = _new_log(label)
        log = open(path, "wb")
        log.write(f"$ {' '.join(cmd)}\n".encode("utf-8", "replace"))  # file names needn't be UTF-8
        log.flush()
        start = log.tell()
    except (OSError, ValueError):
        if log:
            try:
                log.close()
            except OSError:
                pass
        path, log = None, None
    try:
        out = log or subprocess.DEVNULL
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                                start_new_session=True, cwd=os.path.expanduser("~"), env=session_env())
    except (OSError, ValueError) as exc:
        _failure = (label, time.time(), str(exc)[:200])
        return False, str(exc)
    finally:
        if log:
            try:
                log.close()
            except OSError:
                pass
    deadline = time.time() + wait
    while time.time() < deadline:
        code = proc.poll()
        if code is not None:
            if code == 0:
                break
            message = _telling_line(path, start) or f"exited with code {code}"
            _failure = (label, time.time(), message)
            return False, message
        time.sleep(0.1)
    # Exited cleanly, or still running: a window is opening.
    opened(label)
    return True, ""


def opened(label):
    """The app opened fine (or its open window was shown): forget its failure."""
    global _failure
    if _failure and _failure[0] == label:
        _failure = None


def _telling_line(path, offset):
    """The line of a launch's output that best says why it failed."""
    if not path:
        return ""
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            fh.seek(max(offset, fh.tell() - 8000))
            lines = [l.strip() for l in fh.read().decode("utf-8", "replace").splitlines() if l.strip()]
    except OSError:
        return ""
    plain = [l for l in lines if not l.startswith("[")]
    bracketed = [l for l in lines if l.startswith("[")]  # "[pid:...:ERROR:file.cc:1] text", "[ERROR] text"
    # stdout is buffered and stderr is not, so the error isn't always last: prefer
    # a line that reads like an error and isn't one of GTK's harmless start-up notes.
    for pool in ([l for l in plain if ERRORISH.search(l) and not NOISE.search(l)],
                 [l for l in bracketed if ERRORISH.search(l) and not NOISE.search(l)],
                 [l for l in plain if not NOISE.search(l)],
                 lines):
        if pool:
            line = pool[-1]
            return (line.split("] ", 1)[-1] if line.startswith("[") else line)[:200]
    return ""


def last_failure():
    """The newest failed launch as 'label at HH:MM: message', or an empty string."""
    if not _failure:
        return ""
    label, when, message = _failure
    t = time.localtime(when)
    today = time.strftime("%Y%m%d", t) == time.strftime("%Y%m%d")
    return f"{label} at {time.strftime('%H:%M' if today else '%d %b %H:%M', t)}: {message}"


def forget_failure():
    """Closing Gen OS starts Diagnostics afresh."""
    global _failure
    _failure = None


def find_browser():
    for name in ("chromium", "chromium-browser", "firefox-esr", "firefox"):
        path = shutil.which(name)
        if path:
            return path
    return None
