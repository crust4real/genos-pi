"""Gen Files: browse, preview, open and trash files inside the home folder only."""
import mimetypes
import os
import shutil
import subprocess
import sys

HOME = os.path.realpath(os.path.expanduser("~"))
MAX_PREVIEW = 25 * 1024 * 1024

IMAGE = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg"}
TEXT = {".txt", ".md", ".py", ".sh", ".json", ".csv", ".log", ".conf", ".ini", ".cfg", ".yaml", ".yml",
        ".js", ".html", ".css", ".xml", ".toml", ".c", ".h", ".cpp", ".java", ".kt", ".rs", ".go"}
VIDEO = {".mp4", ".webm", ".mkv", ".mov", ".avi"}
AUDIO = {".mp3", ".wav", ".ogg", ".flac", ".m4a"}
ARCHIVE = {".zip", ".tar", ".gz", ".xz", ".bz2", ".7z", ".deb"}


class Outside(Exception):
    pass


def resolve(rel):
    """Map a path relative to home to a real path; refuse anything outside home."""
    rel = (rel or "").replace("\\", "/").lstrip("/")
    full = os.path.realpath(os.path.join(HOME, rel))
    if full != HOME and not full.startswith(HOME + os.sep):
        raise Outside(rel)
    return full


def relative(full):
    r = os.path.relpath(full, HOME).replace(os.sep, "/")
    return "" if r == "." else r


def kind(name, is_dir):
    if is_dir:
        return "folder"
    ext = os.path.splitext(name)[1].lower()
    for k, exts in (("image", IMAGE), ("text", TEXT), ("video", VIDEO), ("audio", AUDIO), ("archive", ARCHIVE)):
        if ext in exts:
            return k
    return "file"


def listing(rel, hidden=False):
    full = resolve(rel)
    if not os.path.isdir(full):
        raise FileNotFoundError(rel)
    items = []
    with os.scandir(full) as it:
        for e in it:
            if not hidden and e.name.startswith("."):
                continue
            try:
                is_dir = e.is_dir()
                st = e.stat()
            except OSError:
                continue
            items.append({"name": e.name, "kind": kind(e.name, is_dir),
                          "size": 0 if is_dir else st.st_size, "mtime": int(st.st_mtime)})
    items.sort(key=lambda i: (i["kind"] != "folder", i["name"].lower()))
    free = shutil.disk_usage(full).free
    return {"path": relative(full), "items": items, "free": free}


def read_file(rel):
    full = resolve(rel)
    if not os.path.isfile(full) or os.path.getsize(full) > MAX_PREVIEW:
        raise FileNotFoundError(rel)
    with open(full, "rb") as fh:
        data = fh.read()
    ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
    if kind(full, False) == "text":
        ctype = "text/plain; charset=utf-8"  # never let a preview run as HTML
    return data, ctype


def open_file(rel):
    import session
    full = resolve(rel)
    if not os.path.exists(full):
        return False, "File not found"
    if sys.platform == "win32":
        os.startfile(full)  # preview on a PC
        return True, ""
    if shutil.which("xdg-open"):
        return session.spawn(["xdg-open", full], label="~/" + relative(full))  # the path: same-named files stay apart
    return False, "No app is set up to open files (xdg-open is missing)"


def entry(rel):
    """The item itself at rel, for rename and trash: a link stays the link.
    resolve() follows links, so trashing a link to a folder would trash the
    folder and leave the link behind. Only the folder holding it must be in home."""
    rel = (rel or "").replace("\\", "/").strip("/")
    name = os.path.basename(rel)
    if not rel or name in (".", ".."):
        return resolve(rel)
    full = os.path.join(resolve(os.path.dirname(rel)), name)
    if not os.path.lexists(full):
        raise ValueError("File not found")
    return full


def _clean_name(name):
    name = (name or "").strip()
    if not name or name in (".", "..") or "/" in name or "\\" in name or "\x00" in name:
        raise ValueError("Bad name")
    return name


def make_folder(rel, name):
    target = os.path.join(resolve(rel), _clean_name(name))
    resolve(relative(target))
    os.makedirs(target, exist_ok=False)
    return True


def rename(rel, name):
    full = entry(rel)
    if full == HOME:
        raise ValueError("Can't rename home")
    target = os.path.join(os.path.dirname(full), _clean_name(name))
    if os.path.lexists(target):
        raise ValueError("A file with that name already exists")
    os.rename(full, target)
    return True


def trash(rel):
    """Move to the desktop Trash (recoverable), never a permanent delete."""
    full = entry(rel)
    if full == HOME:
        raise ValueError("Can't trash home")
    if shutil.which("gio"):
        r = subprocess.run(["gio", "trash", full], capture_output=True)
        return r.returncode == 0
    if shutil.which("trash-put"):
        return subprocess.run(["trash-put", full]).returncode == 0
    raise ValueError("No Trash is available on this system")
