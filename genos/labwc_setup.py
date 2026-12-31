#!/usr/bin/env python3
"""Touch-friendly window settings for labwc, Raspberry Pi OS's desktop.

    python3 labwc_setup.py apply     (install.sh)
    python3 labwc_setup.py remove    (uninstall.sh)

apply adds two things to the user's labwc config, each between genos:begin
and genos:end markers so remove can take exactly them out again:

  rc.xml            a window rule giving Android (Waydroid) windows a title
                    bar, so a touchscreen has a close button back to Gen OS
  themerc-override  finger-sized title bar buttons

The marked blocks are Gen OS's: they are rewritten on every update, so
make your own changes outside them. Nothing outside the markers is changed,
a file that doesn't parse is left alone, your own Waydroid rule or button
settings win, a block you take out isn't added back (delete
~/.config/genos/labwc-setup.json and run install.sh again to bring the
blocks back), and labwc is asked to reload when it's running.
"""
import fnmatch
import json
import os
import re
import signal
import shutil
import sys
import xml.etree.ElementTree as ET

RULE = (
    "\t<!-- genos:begin  Gen OS: Android windows get a title bar with a close button -->\n"
    "\t<windowRules>\n"
    "\t\t<windowRule identifier=\"waydroid*\" serverDecoration=\"yes\"/>\n"
    "\t</windowRules>\n"
    "\t<!-- genos:end -->\n"
)
SKELETON = ('<?xml version="1.0"?>\n'
            '<openbox_config xmlns="http://openbox.org/3.4/rc">\n'
            "</openbox_config>\n")

BUTTONS = (
    "# genos:begin  Gen OS: finger-sized title bar buttons for the touchscreen\n"
    "window.button.width: 44\n"
    "window.button.height: 34\n"
    "window.button.spacing: 6\n"
    "# genos:end\n"
)
BUTTON_KEYS = re.compile(r"^[ \t]*window\.button\.(width|height|spacing)[ \t]*:", re.M)

# Gen OS's marked blocks, with the line break that ends them. A block never
# spans another genos:begin, so a stray marker can't swallow user lines.
_XML_BLOCK = re.compile(
    r"[ \t]*<!--[ \t]*genos:begin\b(?:(?!-->).)*-->"
    r"(?:(?!genos:begin).)*?"
    r"<!--[ \t]*genos:end[ \t]*-->[ \t]*\r?\n?", re.S)
_TXT_BLOCK = re.compile(
    r"^[ \t]*#[ \t]*genos:begin\b[^\n]*\n"
    r"(?:(?!genos:begin).)*?"
    r"^[ \t]*#[ \t]*genos:end[ \t]*\r?(?:\n|\Z)", re.S | re.M)


def config_home():
    return os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")


def config_dir():
    return os.path.join(config_home(), "labwc")


def state_path():
    """Remembers what Gen OS added, so a block you take out stays out."""
    return os.path.join(config_home(), "genos", "labwc-setup.json")


def labwc_processes():
    """(pid, merges_config) for each labwc this user runs."""
    found = []
    uid = os.getuid()
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            if os.stat("/proc/" + pid).st_uid != uid:
                continue
            with open("/proc/%s/cmdline" % pid, "rb") as fh:
                argv = [a.decode("utf-8", "replace") for a in fh.read().split(b"\0") if a]
        except OSError:
            continue
        if argv and os.path.basename(argv[0]) == "labwc":
            merge = any(a in ("-m", "--merge-config") for a in argv[1:])
            found.append((int(pid), merge))
    return found


def _read(path):
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read()


def _write(path, text):
    """Replace the file in one step, keeping its permissions. A symlink is
    followed, so the file it points to is changed and the link stays."""
    path = os.path.realpath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".genos-tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        if os.path.exists(path):
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def _root(text):
    try:
        return ET.fromstring(text.encode("utf-8"))
    except ET.ParseError:
        return None


def _local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _setting(el, name):
    """labwc reads a setting as an attribute or as a child element alike."""
    value = el.get(name)
    if value is None:
        for child in el:
            if _local(child.tag) == name:
                value = child.text or ""
                break
    return (value or "").strip().lower()


def _own_waydroid_rule(root):
    """Does the user have a window rule of their own for Android windows?
    One naming Waydroid counts; a wildcard (like "*") counts when it sets the
    title bar, as it would then fight with Gen OS's rule."""
    for el in root.iter():
        if _local(el.tag) != "windowRule":
            continue
        ident = _setting(el, "identifier")
        if not ident:
            continue
        if "waydroid" in ident:
            return True
        if fnmatch.fnmatchcase("waydroid.com.android.vending", ident) and _setting(el, "serverDecoration"):
            return True
    return False


def apply_rc(path, may_create, state):
    """Add the Android rule to rc.xml. Returns (changed, what happened)."""
    if os.path.exists(path):
        text = _read(path)
        if _root(text) is None:
            return False, "rc.xml doesn't parse; left alone"
        had = bool(_XML_BLOCK.search(text))
        base = _XML_BLOCK.sub("", text)
        root = _root(base)
        if root is None:
            return False, "rc.xml doesn't parse without Gen OS's block; left alone"
        if _own_waydroid_rule(root):
            state["rc"] = "user"            # yours wins, now and on updates
            if had:
                _write(path, base)
                return True, "rc.xml has your own Waydroid rule; Gen OS's rule taken out"
            return False, "rc.xml has your own Waydroid rule; left alone"
    elif may_create:
        text, had, base = None, False, SKELETON
        root = _root(base)
    else:
        return False, ("no rc.xml, and labwc isn't running with merged config files "
                       "(run install.sh from the desktop); skipped")
    if not had and state.get("rc"):
        return False, ("Gen OS's Android title bar rule stays out of rc.xml (you took it out or "
                       "had your own); delete %s and run install.sh to bring it back" % state_path())
    end = base.rfind("</%s>" % _local(root.tag))
    if end < 0:
        return False, "rc.xml's closing tag wasn't found; left alone"
    if end > 0 and base[end - 1] != "\n":
        base = base[:end] + "\n" + base[end:]
        end += 1
    new = base[:end] + RULE + base[end:]
    if _root(new) is None:
        return False, "rc.xml would not parse with the rule; left alone"
    if new == text:
        state["rc"] = True
        return False, "rc.xml already set"
    _write(path, new)
    state["rc"] = True                     # only once it's really written
    return True, "rc.xml: Android title bar rule added"


def apply_theme(path, may_create, state):
    if os.path.exists(path):
        text = _read(path)
    elif may_create:
        text = ""
    else:
        return False, ("no themerc-override, and labwc isn't running with merged config files "
                       "(run install.sh from the desktop); skipped")
    had = bool(_TXT_BLOCK.search(text))
    base = _TXT_BLOCK.sub("", text)
    if BUTTON_KEYS.search(base):
        state["theme"] = "user"
        if had:
            _write(path, base)
            return True, "themerc-override has your own button settings; Gen OS's taken out"
        return False, "themerc-override already sets button sizes; left alone"
    if not had and state.get("theme"):
        return False, ("Gen OS's button sizes stay out of themerc-override (you took them out or "
                       "set your own); delete %s and run install.sh to bring them back" % state_path())
    if base and not base.endswith("\n"):
        base += "\n"
    new = base + BUTTONS
    if new == text:
        state["theme"] = True
        return False, "themerc-override already set"
    _write(path, new)
    state["theme"] = True
    return True, "themerc-override: bigger title bar buttons"


def remove_rc(path, state):
    state.pop("rc", None)
    if not os.path.exists(path):
        return False, "no rc.xml"
    text = _read(path)
    new = _XML_BLOCK.sub("", text)
    if new == text:
        return False, "rc.xml has nothing of Gen OS's"
    if _root(new) is None:
        return False, "rc.xml wouldn't parse without Gen OS's block; left alone"
    if new.strip() == SKELETON.strip():
        os.remove(os.path.realpath(path))    # Gen OS created it; nothing else in it
        return True, "rc.xml removed (Gen OS had created it)"
    _write(path, new)
    return True, "rc.xml: Android title bar rule removed"


def remove_theme(path, state):
    state.pop("theme", None)
    if not os.path.exists(path):
        return False, "no themerc-override"
    text = _read(path)
    new = _TXT_BLOCK.sub("", text)
    if new == text:
        return False, "themerc-override has nothing of Gen OS's"
    if not new.strip():
        os.remove(os.path.realpath(path))
        return True, "themerc-override removed (only Gen OS's lines were in it)"
    _write(path, new)
    return True, "themerc-override: Gen OS's button sizes removed"


def load_state():
    try:
        with open(state_path(), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state):
    path = state_path()
    try:
        if state:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(state, fh)
        elif os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def reload_labwc(procs):
    for pid, _ in procs:
        try:
            os.kill(pid, signal.SIGHUP)     # what `labwc --reconfigure` sends
        except OSError:
            pass


def _guard(name, step, *args):
    try:
        return step(*args)
    except (OSError, UnicodeDecodeError) as exc:
        return False, "couldn't change %s: %s" % (name, exc)


def main(argv):
    action = argv[1] if len(argv) > 1 else ""
    if action not in ("apply", "remove"):
        print(__doc__.strip().splitlines()[0])
        print("usage: labwc_setup.py apply|remove")
        return 2
    if action == "apply" and not shutil.which("labwc"):
        print("labwc isn't installed; window settings skipped")
        return 0
    procs = labwc_processes() if sys.platform.startswith("linux") else []
    # Without --merge-config labwc reads only the first rc.xml it finds, so a
    # new file in ~/.config would hide the system one. Only create files when
    # the running labwc merges them (Raspberry Pi OS starts it with -m).
    may_create = any(merge for _, merge in procs)
    d = config_dir()
    rc, theme = os.path.join(d, "rc.xml"), os.path.join(d, "themerc-override")
    state = load_state()
    if action == "apply":
        results = [_guard("rc.xml", apply_rc, rc, may_create, state),
                   _guard("themerc-override", apply_theme, theme, may_create, state)]
    else:
        results = [_guard("rc.xml", remove_rc, rc, state),
                   _guard("themerc-override", remove_theme, theme, state)]
    save_state(state)
    for _, note in results:
        print(note)
    if any(changed for changed, _ in results):
        reload_labwc(procs)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
