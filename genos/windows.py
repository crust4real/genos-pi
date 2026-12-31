"""Find open windows and bring one to the front.

Gen OS runs as a fullscreen kiosk, so a window that ends up behind it (an
Android app from Waydroid, say) can't be reached by touch. This module
speaks just enough of the Wayland wire protocol, stdlib only, to use the
compositor's wlr-foreign-toplevel-management interface (the one panels use
for their task lists): list top-level windows and activate one.

Works on labwc (Raspberry Pi OS) and other wlroots compositors. Anywhere
else the functions return [] / False / None and Gen OS carries on.
"""

import fnmatch
import glob
import os
import re
import socket
import struct
import time

MANAGER = "zwlr_foreign_toplevel_manager_v1"
SEAT = "wl_seat"

# zwlr_foreign_toplevel_handle_v1 state values.
_STATE = {0: "maximized", 1: "minimized", 2: "activated", 3: "fullscreen"}
_ERRORS = (OSError, ValueError, struct.error)   # socket.timeout is an OSError


class WaylandError(ValueError):
    pass


def _string(s):
    data = s.encode("utf-8") + b"\0"
    return struct.pack("<I", len(data)) + data + b"\0" * (-len(data) % 4)


def _read_string(payload, at):
    (n,) = struct.unpack_from("<I", payload, at)
    at += 4
    if at + n > len(payload):
        raise WaylandError("string runs past its message")
    text = payload[at:at + max(n - 1, 0)].decode("utf-8", "replace")
    return text, at + n + (-n % 4)


def _read_array(payload, at):
    (n,) = struct.unpack_from("<I", payload, at)
    at += 4
    if at + n > len(payload):
        raise WaylandError("array runs past its message")
    return payload[at:at + n], at + n + (-n % 4)


def _socket_path():
    runtime = os.environ.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid()
    display = os.environ.get("WAYLAND_DISPLAY")
    if not display:
        # Started without the session's variables (over SSH, say): use the
        # session's socket, as session.session_env() does for launched apps.
        socks = sorted(p for p in glob.glob(os.path.join(runtime, "wayland-*"))
                       if not p.endswith(".lock"))
        display = socks[0] if socks else "wayland-0"
    return display if os.path.isabs(display) else os.path.join(runtime, display)


def _newest_first(sock):
    """Does the compositor announce existing windows newest first?

    The protocol leaves the order open. wlroots up to 0.19 lists the newest
    window first; 0.20 and later list the oldest first. Ask the kernel which
    process is on the other end and look at the wlroots it has loaded."""
    try:
        cred = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        pid = struct.unpack("3i", cred)[0]
        with open("/proc/%d/maps" % pid, encoding="utf-8", errors="replace") as fh:
            maps = fh.read()
    except (OSError, AttributeError, struct.error):
        return False
    return _wlroots_newest_first(maps)


def _wlroots_newest_first(maps):
    m = re.search(r"libwlroots-0\.(\d+)\.so", maps)
    if m:
        return int(m.group(1)) < 20
    # Before 0.18 the library was plainly libwlroots.so.N (0.14-0.17): newest first.
    # No wlroots at all (built in, or not wlroots): assume the current order.
    return bool(re.search(r"libwlroots\.so\.\d+", maps))


class _Session:
    """One connection: bind the manager, follow the windows."""

    def __init__(self, timeout):
        self.timeout = timeout
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self.sock.settimeout(timeout)
            self.sock.connect(_socket_path())
            self.buf = b""
            self.next = 2                     # 1 is wl_display
            self.globals = {}                 # interface -> (name, version)
            self.windows = {}                 # handle id -> dict
            self.arrived = 0                  # order windows were announced in
            self.seat = None
            self.manager = None
            self.registry = self._new()
            self._send(1, 1, struct.pack("<I", self.registry))   # get_registry
            self._roundtrip()
        except BaseException:
            self.sock.close()
            raise

    def _new(self):
        oid = self.next
        self.next += 1
        return oid

    def _send(self, obj, opcode, payload=b""):
        size = 8 + len(payload)
        self.sock.sendall(struct.pack("<II", obj, (size << 16) | opcode) + payload)

    def _bind(self, interface, max_version):
        name, version = self.globals[interface]
        oid = self._new()
        self._send(self.registry, 0, struct.pack("<I", name) + _string(interface)
                   + struct.pack("<II", min(version, max_version), oid))
        return oid

    def _event(self, deadline):
        """The next message, or None once the deadline passes."""
        while True:
            if len(self.buf) >= 8:
                obj, word = struct.unpack_from("<II", self.buf)
                size = word >> 16
                if size < 8:
                    raise WaylandError("bad message from the compositor")
                if len(self.buf) >= size:
                    payload, self.buf = self.buf[8:size], self.buf[size:]
                    return obj, word & 0xFFFF, payload
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            self.sock.settimeout(left)
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                return None
            if not chunk:
                raise WaylandError("the compositor closed the connection")
            self.buf += chunk

    def _roundtrip(self, timeout=None):
        done = self._new()
        self._send(1, 0, struct.pack("<I", done))             # wl_display.sync
        deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
        while True:
            msg = self._event(deadline)
            if msg is None:
                raise socket.timeout("Wayland compositor did not answer")
            if msg[0] == done:
                return
            self._dispatch(*msg)

    def _dispatch(self, obj, op, payload):
        if obj == 1 and op == 0:                              # wl_display.error
            _, code = struct.unpack_from("<II", payload)
            message, _ = _read_string(payload, 8)
            raise WaylandError("compositor error %d: %s" % (code, message))
        if obj == self.registry and op == 0:                  # global
            (name,) = struct.unpack_from("<I", payload)
            interface, at = _read_string(payload, 4)
            (version,) = struct.unpack_from("<I", payload, at)
            self.globals[interface] = (name, version)
        elif obj == self.manager and op == 0:                 # toplevel
            (handle,) = struct.unpack_from("<I", payload)
            self.arrived += 1
            self.windows[handle] = {"id": handle, "app_id": "", "title": "",
                                    "state": set(), "done": False, "closed": False,
                                    "arrived": self.arrived, "seen": time.monotonic()}
        elif obj in self.windows:
            w = self.windows[obj]
            if op == 0:
                w["title"], _ = _read_string(payload, 0)
            elif op == 1:
                w["app_id"], _ = _read_string(payload, 0)
            elif op == 4:
                raw, _ = _read_array(payload, 0)
                w["state"] = {_STATE.get(v, str(v))
                              for (v,) in struct.iter_unpack("<I", raw[:len(raw) // 4 * 4])}
            elif op == 5:
                w["done"] = True
            elif op == 6:
                w["closed"] = True

    def collect(self):
        """The open windows, oldest first."""
        if MANAGER not in self.globals:
            return []
        self.manager = self._bind(MANAGER, 3)
        if SEAT in self.globals:
            self.seat = self._bind(SEAT, 1)
        self._roundtrip()
        found = [w for w in self.windows.values() if not w["closed"]]
        if _newest_first(self.sock):
            found.reverse()
            for i, w in enumerate(found, 1):       # windows that open later
                w["arrived"] = i - len(found)      # still count as newer
        self.existing = {w["id"] for w in found}
        return found

    def activate(self, window):
        """Raise and focus the window. True once the request is sent."""
        if self.seat is None:
            return False
        if "minimized" in window["state"]:
            self._send(window["id"], 3)                       # unset_minimized
        self._send(window["id"], 4, struct.pack("<I", self.seat))  # activate
        try:
            self._roundtrip(timeout=1.0)      # flush; a slow answer still means it was sent
        except _ERRORS:
            pass
        return True

    def bring_forward_new(self, pattern, wait, settle, follow, on_seen=None):
        """Wait for windows that open after collect() and match the pattern.
        Once their number has held still for `settle` seconds, activate the
        newest. Keep watching `follow` seconds more, in case the app's real
        window opens after a splash window. on_seen() is called once, when
        the first such window appears. True if one was activated."""
        end = time.monotonic() + wait
        follow_end = None             # set at the first raise
        count, changed, raised = 0, None, None
        while True:
            now = time.monotonic()
            new = [w for w in self.windows.values()
                   if w["id"] not in self.existing and w["done"] and not w["closed"]
                   and matches(w, pattern)
                   and (follow_end is None or w["seen"] < follow_end)]
            if len(new) != count and (follow_end is None or now < follow_end):
                count, changed = len(new), now
                if new and on_seen is not None:
                    seen, on_seen = on_seen, None
                    seen()
            pending = bool(new) and now - changed < settle
            if new and not pending:
                newest = max(new, key=lambda w: w["arrived"])
                if newest is not raised:
                    self.activate(newest)
                    raised = newest
                    if follow_end is None:
                        follow_end = now + follow
            stop = follow_end if follow_end is not None else end
            if now >= stop and not pending:
                return raised is not None
            msg = self._event(max(changed + settle if pending else stop, now + 0.05))
            if msg is not None:
                self._dispatch(*msg)

    def close(self):
        try:
            if self.manager is not None:
                self._send(self.manager, 0)                   # stop
        except OSError:
            pass
        self.sock.close()


def matches(window, *patterns):
    """Does the window's app_id match one of the shell patterns? (any case)"""
    app_id = window["app_id"].lower()
    return any(fnmatch.fnmatchcase(app_id, p.lower()) for p in patterns)


def _public(w):
    return {"app_id": w["app_id"], "title": w["title"], "state": sorted(w["state"])}


def _open(timeout):
    try:
        return _Session(timeout)
    except _ERRORS:
        return None


def list_windows(timeout=2.0):
    """Open top-level windows, oldest first, or [] if they can't be listed."""
    s = _open(timeout)
    if s is None:
        return []
    try:
        return [_public(w) for w in s.collect()]
    except _ERRORS:
        return []
    finally:
        s.close()


def bring_forward(*patterns, timeout=2.0):
    """Activate the newest window whose app_id matches one of the shell
    patterns (case-insensitive). True if one was found and activated."""
    s = _open(timeout)
    if s is None:
        return False
    try:
        match = [w for w in s.collect() if matches(w, *patterns)]
        return bool(match) and s.activate(match[-1])
    except _ERRORS:
        return False
    finally:
        s.close()


class Watch:
    """Notes the open windows now, so a window opened later can be told apart.

        w = windows.watch()          # before launching the app
        ... launch it ...
        w.bring_forward_new("waydroid.com.example")   # blocks; run in a thread
    """

    def __init__(self, session):
        self._s = session

    def bring_forward_new(self, pattern, wait=240.0, settle=2.0, follow=6.0, on_seen=None):
        try:
            return self._s.bring_forward_new(pattern, wait, settle, follow, on_seen)
        except _ERRORS:
            return False
        finally:
            self.close()

    def close(self):
        if self._s is not None:
            self._s.close()
            self._s = None


def watch(timeout=2.0):
    """A Watch, or None if windows can't be followed here."""
    s = _open(timeout)
    if s is None:
        return None
    try:
        if MANAGER not in s.globals or SEAT not in s.globals:
            s.close()
            return None
        s.collect()
        return Watch(s)
    except _ERRORS:
        s.close()
        return None


if __name__ == "__main__":
    import json
    import sys
    if len(sys.argv) > 1:
        print(bring_forward(*sys.argv[1:]))
    else:
        print(json.dumps(list_windows(), indent=1))
