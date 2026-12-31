#!/usr/bin/env python3
"""Touch-friendly window settings for labwc, Raspberry Pi OS's desktop.

    python3 labwc_setup.py apply     (install.sh)
    python3 labwc_setup.py remove    (uninstall.sh)

apply adds two things to the user's labwc config, each between genos:begin
and genos:end markers so remove can take exactly them out again:

  rc.xml            a window rule giving Android (Waydroid) windows a title
                    bar, so a touchscreen has a close button back to Gen OS
  themerc-override  finger-sized title bar buttons

and it switches the touchscreen from mouse emulation to real touch: the
mouseEmulation="yes" that Raspberry Pi OS's autotouch writes on the <touch>
line of rc.xml becomes "no", so a swipe scrolls in every app instead of
selecting text. Each screen is switched once, the first time Gen OS sees it;
after that it keeps what it has (Settings -> Keyboard & touch, Screen
Configuration or a hand edit may have changed it), and remove puts back the
value it had where Gen OS's value is still there. The touch choice is kept in
~/.config/genos/touch.json.

The marked blocks are Gen OS's: they are rewritten on every update, so make
your own changes outside them. Apart from the touchscreen's mouseEmulation
value, nothing outside the markers is changed. A file that doesn't parse is
left alone, your own Waydroid rule or button settings win, a block you take
out isn't added back (delete ~/.config/genos/labwc-setup.json and run
install.sh again to bring the blocks back; that leaves touch as it is), and
labwc is asked to reload when it's running.
"""
import fnmatch
import json
import os
import re
import signal
import shutil
import sys
import tempfile
import threading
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


# labwc's spellings of a true boolean: yes/true/on in any case, or "1". Anything
# else (no, false, off, 0, or a value labwc doesn't know) leaves mouse
# emulation off. Nothing is trimmed, as labwc doesn't trim either.
ON = {"yes", "true", "on", "1"}
_TOUCH_TAG = re.compile(r"<touch\b[^>]*>", re.S)
_EMULATION = re.compile(r"""(\bmouseEmulation[ \t]*=[ \t]*)(["'])([^"']*)\2""")
_DEVICE = re.compile(r"""\bdeviceName[ \t]*=[ \t]*(["'])(.*?)\1""", re.S)
_COMMENT = re.compile(r"<!--.*?-->", re.S)


def config_home():
    return os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")


def config_dir():
    return os.path.join(config_home(), "labwc")


def state_path():
    """Remembers which blocks Gen OS added, so a block you take out stays out."""
    return os.path.join(config_home(), "genos", "labwc-setup.json")


def touch_state_path():
    """Remembers the touchscreens Gen OS has set and what they had before. Kept
    apart from labwc-setup.json, so deleting that one to get the blocks back
    doesn't forget the touch choice or what uninstall should put back."""
    return os.path.join(config_home(), "genos", "touch.json")


def labwc_processes():
    """(pid, merges_config) for each labwc this user runs."""
    found = []
    if not sys.platform.startswith("linux"):
        return found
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
    followed, so the file it points to is changed and the link stays. Each
    write gets its own temporary file, so two at once can't trip each other."""
    path = os.path.realpath(path)
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix="." + os.path.basename(path) + ".", suffix=".genos-tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        if os.path.exists(path):
            shutil.copymode(path, tmp)
        else:
            os.chmod(tmp, 0o644)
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


# ---------------------------------------------------------------- touch

_lock = threading.Lock()   # Settings requests run on the server's threads


def is_on(value):
    return value.lower() in ON


def _touch_tags(text):
    """(start, end, deviceName, mouseEmulation value as written, or None) for
    each <touch> start tag in rc.xml that isn't inside a comment."""
    hidden = [m.span() for m in _COMMENT.finditer(text)]
    found = []
    for m in _TOUCH_TAG.finditer(text):
        if any(a <= m.start() < b for a, b in hidden):
            continue
        tag = m.group(0)
        dev, emu = _DEVICE.search(tag), _EMULATION.search(tag)
        found.append((m.start(), m.end(), xml_unescape(dev.group(2)) if dev else "",
                      emu.group(3) if emu else None))
    return found


def _screens(text):
    """{deviceName: mouseEmulation value} for the touchscreens rc.xml sets. When
    a screen has more than one line, the last one counts, as in labwc."""
    return {dev: emu for _, _, dev, emu in _touch_tags(text) if emu is not None}


def xml_unescape(value):
    for ent, ch in (("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'"), ("&amp;", "&")):
        value = value.replace(ent, ch)
    return value


def _rewrite(text, pick):
    """Set mouseEmulation on each <touch> line to pick(device, value), leaving
    the line alone when pick returns None. Only the value changes, so autotouch
    (which looks for "touch.*mouseEmulation" on one line) still leaves the line
    alone. Returns (text, names of the screens changed)."""
    out, last, changed = [], 0, []
    for start, end, dev, emu in _touch_tags(text):
        new = None if emu is None else pick(dev, emu)
        if new is None or new == emu:
            continue
        tag = _EMULATION.sub(lambda m: m.group(1) + m.group(2) + new + m.group(2), text[start:end], count=1)
        out += [text[last:start], tag]
        last = end
        if dev not in changed:
            changed.append(dev)
    out.append(text[last:])
    return "".join(out), changed


def set_touch(text, real, only=None):
    """Real touch ("no") or mouse emulation ("yes") for the screens in rc.xml;
    only: just these device names. Returns (text, names changed)."""
    def pick(dev, emu):
        if (only is not None and dev not in only) or is_on(emu) != real:
            return None                      # not asked for, or already that way
        return "no" if real else "yes"
    return _rewrite(text, pick)


def screen_names(path=None):
    """The touchscreens rc.xml has a mouseEmulation setting for."""
    try:
        return sorted(_screens(_read(path or os.path.join(config_dir(), "rc.xml"))))
    except (OSError, UnicodeDecodeError):
        return []


def touch_status(path=None):
    """{"available": a touchscreen line Gen OS can switch, "real": real touch,
    "notice": the installer switched it and Gen OS hasn't said so yet}."""
    path = path or os.path.join(config_dir(), "rc.xml")
    try:
        text = _read(path)
    except (OSError, UnicodeDecodeError):
        return {"available": False, "real": False, "notice": False}
    screens = _screens(text)
    ok = bool(screens) and _root(text) is not None
    return {"available": ok, "real": bool(screens) and not any(is_on(v) for v in screens.values()),
            "notice": ok and bool(load_state(touch_state_path()).get("notice"))}


def _change(path, pick):
    """Apply _rewrite to rc.xml. Returns (names changed, or None when rc.xml
    can't be changed, and why)."""
    text = _read(path)
    if _root(text) is None:
        return None, "rc.xml doesn't parse; touch left alone"
    new, changed = _rewrite(text, pick)
    if changed:
        if _root(new) is None:
            return None, "rc.xml would not parse with the change; touch left alone"
        _write(path, new)
    return changed, ""


def _record(state, before, changed, value):
    """Note what each changed screen had before Gen OS first changed it, and
    the value Gen OS wrote, so remove only undoes what is still Gen OS's."""
    orig, wrote = state.setdefault("orig", {}), state.setdefault("wrote", {})
    for dev in changed:
        orig.setdefault(dev, before[dev])
        wrote[dev] = value


def apply_touch(path, state):
    """Installer: real touch for each screen Gen OS hasn't set before. A screen
    it has set keeps what it has now, and mouse emulation chosen in Settings
    keeps the installer away from touch altogether."""
    if not os.path.exists(path):
        return False, "no rc.xml; touch left as it is"
    if state.get("mode") == "mouse":
        return False, "touch: mouse emulation was chosen in Settings; left alone"
    screens = _screens(_read(path))
    if not screens:
        return False, "no touchscreen settings in rc.xml; touch left as it is"
    seen = set(state.get("seen", []))
    new = {dev for dev, emu in screens.items() if dev not in seen and is_on(emu)}
    changed, note = _change(path, lambda dev, emu: "no" if dev in new and is_on(emu) else None)
    if changed is None:
        return False, note
    state["seen"] = sorted(seen | set(screens))
    _record(state, screens, changed, "no")
    if not changed:
        return False, ("touch: already real touch" if set(screens) - seen
                       else "touch: left as it is (set before)")
    state["notice"] = True
    return True, "rc.xml: real touch for %s (swipe to scroll in every app)" % ", ".join(changed)


def remove_touch(path, state):
    """Uninstall: each screen Gen OS changed gets back the value it had, unless
    it has been changed again since."""
    orig, wrote = state.get("orig") or {}, state.get("wrote") or {}
    state.clear()
    if not orig or not os.path.exists(path):
        return False, "touch left as it is"
    changed, note = _change(path, lambda dev, emu: orig[dev] if dev in orig and emu == wrote.get(dev) else None)
    if changed is None:
        return False, note
    if not changed:
        return False, "touch left as it is"
    return True, "rc.xml: touch set back to how it was for %s" % ", ".join(changed)


def set_touch_mode(real):
    """Settings switch, for every touchscreen in rc.xml. Returns (ok, message)."""
    path = os.path.join(config_dir(), "rc.xml")
    with _lock:
        try:
            text = _read(path)
        except (OSError, UnicodeDecodeError):
            text = ""
        screens = _screens(text) if _root(text) is not None else {}
        if not screens:
            return False, "No touchscreen settings found in labwc's rc.xml"
        value = "no" if real else "yes"
        try:
            changed, note = _change(path, lambda dev, emu: value if is_on(emu) == real else None)
        except (OSError, UnicodeDecodeError) as exc:
            return False, "Couldn't change rc.xml: %s" % exc
        if changed is None:
            return False, note
        state = load_state(touch_state_path())
        _record(state, screens, changed, value)
        state["seen"] = sorted(set(state.get("seen", [])) | set(screens))
        if real:
            state.pop("mode", None)
        else:
            state["mode"] = "mouse"
        state.pop("notice", None)
        save_state(state, touch_state_path())
    if changed:
        reload_labwc(labwc_processes())
    return True, ("Real touch: swipe to scroll in every app" if real
                  else "Touch works like a mouse again")


def touch_notice_seen():
    """Gen OS has shown that the installer switched to real touch."""
    with _lock:
        state = load_state(touch_state_path())
        if state.pop("notice", None):
            save_state(state, touch_state_path())
    return True, ""


def load_state(path=None):
    try:
        with open(path or state_path(), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state, path=None):
    path = path or state_path()
    try:
        if state:
            _write(path, json.dumps(state, sort_keys=True))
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
    procs = labwc_processes()
    # Without --merge-config labwc reads only the first rc.xml it finds, so a
    # new file in ~/.config would hide the system one. Only create files when
    # the running labwc merges them (Raspberry Pi OS starts it with -m).
    may_create = any(merge for _, merge in procs)
    d = config_dir()
    rc, theme = os.path.join(d, "rc.xml"), os.path.join(d, "themerc-override")
    state, touch = load_state(), load_state(touch_state_path())
    if action == "apply":
        results = [_guard("rc.xml", apply_rc, rc, may_create, state),
                   _guard("themerc-override", apply_theme, theme, may_create, state),
                   _guard("rc.xml", apply_touch, rc, touch)]
    else:
        results = [_guard("rc.xml", remove_rc, rc, state),
                   _guard("themerc-override", remove_theme, theme, state),
                   _guard("rc.xml", remove_touch, rc, touch)]
    save_state(state)
    save_state(touch, touch_state_path())
    for _, note in results:
        print(note)
    if any(changed for changed, _ in results):
        reload_labwc(procs)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
