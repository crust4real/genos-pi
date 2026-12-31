"""Gen OS updates: check GitHub for a newer release and install it.

Only this project's own release on GitHub is ever downloaded (over HTTPS with
certificate checks on). The archive is unpacked safely into a cache folder,
checked, and installed with its own install.sh, which restarts the server.
"""
import json
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.request

import session
from settings_api import AUTOSTART, VERSION
from web_api import SSL_CTX, UA

REPO = "crust4real/genos-pi"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
ASSET_URL = f"https://github.com/{REPO}/releases/download/{{tag}}/GenOS-Pi.tar.gz"
CACHE = os.path.join(os.path.expanduser("~"), ".cache", "genos-update")
IS_LINUX = sys.platform.startswith("linux")
MAX_DOWNLOAD = 50 * 1024 * 1024

_state = {"checked": 0.0, "latest": None, "notes": "", "status": "idle", "message": ""}
_lock = threading.Lock()


def _ver(v):
    try:
        return tuple(int(x) for x in v.lstrip("v").split(".")[:3])
    except ValueError:
        return (0,)


def _get(url, limit):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=20, context=SSL_CTX) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Download is too large")
    return data


def check(force=False):
    """Returns the current/latest versions. GitHub is asked at most once an hour."""
    with _lock:
        if force or time.time() - _state["checked"] > 3600 or not _state["latest"]:
            try:
                rel = json.loads(_get(LATEST_API, 2 * 1024 * 1024))
                _state.update(latest=rel["tag_name"].lstrip("v"), notes=(rel.get("body") or "")[:1500],
                              checked=time.time(), message="")
            except Exception as exc:  # noqa: BLE001 - offline, rate limit, ...
                _state["message"] = f"Couldn't check for updates ({exc.__class__.__name__})"
                return _summary()
        return _summary()


def _summary():
    latest = _state["latest"]
    return {"current": VERSION, "latest": latest, "available": bool(latest) and _ver(latest) > _ver(VERSION),
            "notes": _state["notes"], "status": _state["status"], "message": _state["message"],
            "canInstall": IS_LINUX}


def _safe_extract(archive, dest):
    """Unpack only regular files and folders that stay inside dest (no links, no ../)."""
    root = os.path.realpath(dest)
    with tarfile.open(archive, "r:gz") as tar:
        for m in tar.getmembers():
            target = os.path.realpath(os.path.join(dest, m.name))
            if not (target == root or target.startswith(root + os.sep)):
                raise ValueError(f"Unsafe path in update: {m.name}")
            if not (m.isfile() or m.isdir()):
                raise ValueError(f"Unexpected entry in update: {m.name}")
        for m in tar.getmembers():
            target = os.path.join(dest, m.name)
            if m.isdir():
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with tar.extractfile(m) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            os.chmod(target, 0o755 if m.mode & 0o111 else 0o644)


def prepare(tag):
    """Download and unpack a release; returns the folder holding install.sh."""
    shutil.rmtree(CACHE, ignore_errors=True)
    os.makedirs(CACHE)
    archive = os.path.join(CACHE, "GenOS-Pi.tar.gz")
    with open(archive, "wb") as fh:
        fh.write(_get(ASSET_URL.format(tag="v" + tag.lstrip("v")), MAX_DOWNLOAD))
    _safe_extract(archive, os.path.join(CACHE, "x"))
    src = os.path.join(CACHE, "x", "GenOS-Pi")
    with open(os.path.join(src, "genos", "VERSION")) as fh:
        got = fh.read().strip()
    if got != tag.lstrip("v") or not os.path.isfile(os.path.join(src, "install.sh")):
        raise ValueError("The downloaded update doesn't look right; nothing was changed")
    return src


def _install_worker(tag):
    try:
        src = prepare(tag)
        _state.update(status="installing", message=f"Installing Gen OS {tag}…")
        args = ["bash", os.path.join(src, "install.sh")]
        if os.path.exists(AUTOSTART):
            args.append("--autostart")
        log = open(os.path.join(CACHE, "install.log"), "wb")
        # install.sh stops this server and starts the new one; it runs in its own session.
        subprocess.Popen(args, cwd=src, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                         start_new_session=True, env=session.session_env())
    except Exception as exc:  # noqa: BLE001 - reported to the Settings page
        _state.update(status="failed", message=f"Update failed: {exc}")


def install():
    info = check()
    if not info["available"]:
        return False, "Gen OS is up to date"
    if not IS_LINUX:
        return False, "Updates install on the Pi only"
    if _state["status"] in ("downloading", "installing"):
        return True, _state["message"]
    _state.update(status="downloading", message=f"Downloading Gen OS {info['latest']}…")
    threading.Thread(target=_install_worker, args=(info["latest"],), daemon=True).start()
    return True, _state["message"]
