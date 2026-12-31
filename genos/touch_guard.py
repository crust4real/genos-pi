#!/usr/bin/env python3
"""Gen OS touchscreen guard: brings a USB touchscreen back when it stops
answering on USB.

    sudo python3 touch_guard.py install     copy it to /usr/local/lib/genos and start the service
    sudo python3 touch_guard.py uninstall   stop the service and remove it
    python3 touch_guard.py status           the touchscreens it watches and what it has done

Some USB touch panels (a QDtech MPI1001 on a Raspberry Pi 5, for one) stop
answering on USB now and then. The kernel resets them, the reset fails, and
touch stays dead until the panel is unplugged. The guard remembers the USB
port of each touchscreen it has seen working. When one is gone and the port's
hub says something is still plugged in there, it:

  1. turns that port off and on, so the panel is set up again,
  2. then resets the panel over USB (one that is set up again can stay
     silent until it is reset),
  3. on a Raspberry Pi 5, from the second try, turns off power to every USB
     socket for 3 seconds instead of step 1: the four sockets share one power
     switch, so one socket can't be powered off alone. A panel that hangs
     sometimes needs that. Never while any USB disk is plugged in, and once
     per outage if it doesn't help.

The first try comes 10 seconds after the panel goes and the second half a
minute after that, so touch is back within about a minute; later tries back
off to once an hour. A panel you unplug, deauthorize or switch off is left alone,
and so is a port you have switched off. It needs Linux 6.5 or later.

Installing needs root once. The service runs as root with no capabilities
and no network; it can write only USB port switches and other device
attributes under /sys/devices, USB device nodes and its own state folder.
"""
import array
import errno
import glob
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import time

SYS = "/sys"
DEV = "/dev"
UDEV = "/run/udev/data"
STATE_DIR = "/var/lib/genos-touch-guard"
LIB = "/usr/local/lib/genos/touch_guard.py"
UNIT_NAME = "genos-touch-guard.service"
UNIT = "/etc/systemd/system/" + UNIT_NAME

POLL = 3                     # seconds between looks
GRACE = 10                   # the kernel's own retries are over by then (about 4 s)
BACKOFF = [30, 60, 300, 900, 1800, 3600]   # from the start of each try; the last one repeats
OFF = 3                      # seconds a port (or every port) stays off
FOUND_WAIT = 15              # seconds to wait for the panel to be set up again
POWER_FROM_TRY = 1           # 0-based: the second try cuts power to every socket
EVENTS = 20                  # how many events state.json keeps

USBDEVFS_RESET = 0x5514      # _IO('U', 20), what usbreset sends
_CTRL = "@BBHHHIP"           # struct usbdevfs_ctrltransfer
USBDEVFS_CONTROL = (3 << 30) | (struct.calcsize(_CTRL) << 16) | (ord("U") << 8) | 0   # _IOWR('U', 0, ...)
PORT_CONNECTION = 0x0001     # wPortStatus bit: something is plugged in
INPUT_PROP_DIRECT = 0x2      # a touchscreen, not a touchpad

UNIT_TEXT = """\
[Unit]
Description=Gen OS touchscreen guard (brings a USB touchscreen back when it stops answering)

[Service]
ExecStart=/usr/bin/python3 -I {lib} run
Restart=on-failure
RestartSec=10
StateDirectory=genos-touch-guard
StateDirectoryMode=0755
UMask=0022
# Root, but with no capabilities: it only writes root-owned files (USB port
# switches under /sys/devices, USB device nodes, its state folder).
CapabilityBoundingSet=
NoNewPrivileges=yes
ProtectSystem=strict
ProtectKernelTunables=yes
ReadWritePaths=/sys/devices
ProtectHome=yes
PrivateTmp=yes
PrivateNetwork=yes
RestrictAddressFamilies=AF_UNIX
DevicePolicy=closed
DeviceAllow=char-usb_device rw
NoExecPaths=/var/lib/genos-touch-guard
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectHostname=yes
RestrictNamespaces=yes
RestrictRealtime=yes
RestrictSUIDSGID=yes
LockPersonality=yes
MemoryDenyWriteExecute=yes
SystemCallArchitectures=native

[Install]
WantedBy=multi-user.target
"""


def log(msg):
    print(msg, flush=True)                # to the journal: journalctl -u genos-touch-guard


def _read(path, default=""):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read().strip()
    except OSError:
        return default


def _write(path, value):
    with open(path, "w") as fh:
        fh.write(value)


# ---------------------------------------------------------------- finding touchscreens

def _usb_device_of(path):
    """The USB device folder (it has idVendor and busnum) holding a sysfs path."""
    path, top = os.path.realpath(path), os.path.realpath(SYS)
    while path.startswith(top + os.sep):
        if os.path.isfile(os.path.join(path, "idVendor")) and os.path.isfile(os.path.join(path, "busnum")):
            return path
        path = os.path.dirname(path)
    return None


def _is_touchscreen(inp):
    """udev's answer (ID_INPUT_TOUCHSCREEN, what libinput and the desktop go
    by) for an input device; without udev's record, the kernel's direct-touch
    mark."""
    answered = False
    for ev in glob.glob(os.path.join(inp, "event*")):
        rec = os.path.join(UDEV, "c" + _read(os.path.join(ev, "dev")))
        if os.path.isfile(rec):
            answered = True
            if "E:ID_INPUT_TOUCHSCREEN=1" in _read(rec).splitlines():
                return True
    if answered:
        return False
    try:
        props = int((_read(os.path.join(inp, "properties"), "0").split() or ["0"])[-1], 16)
    except ValueError:
        return False
    return bool(props & INPUT_PROP_DIRECT) and \
        _read(os.path.join(inp, "capabilities", "abs"), "0").replace(" ", "").strip("0") != ""


def touchscreens():
    """{USB device name ("1-1"): {"port", "id", "name"}} for each USB touchscreen
    present now; port is the USB port's sysfs folder."""
    found = {}
    base = os.path.join(SYS, "class", "input")
    try:
        entries = sorted(os.listdir(base))
    except OSError:
        return found
    for entry in entries:
        p = os.path.join(base, entry)
        if not entry.startswith("input") or not _is_touchscreen(p):
            continue
        usb = _usb_device_of(p)
        if not usb:
            continue                     # not on USB (a test device, a DSI panel...)
        port = os.path.realpath(os.path.join(usb, "port"))
        if not (os.path.isfile(os.path.join(port, "disable")) and os.path.isfile(os.path.join(port, "state"))):
            continue                     # kernel before 6.5: it can't be watched safely
        found[os.path.basename(usb)] = {"port": port, "id": _usb_id(usb), "name": _read(os.path.join(p, "name"))}
    return found


def port_state(port):
    """What the kernel last set up on a port: "configured", "addressed",
    "default"... This is not whether anything is plugged in: after a failed
    set-up it keeps the old value even once the port is empty."""
    return _read(os.path.join(port, "state"), None)


def port_connected(port):
    """Ask the port's hub whether something is plugged in (GET_STATUS and its
    connection bit, as uhubctl does). None when the hub can't be asked."""
    m = re.search(r"-port(\d+)$", port)
    hub = os.path.dirname(os.path.dirname(port))      # .../usb1/1-0:1.0/usb1-port1 -> usb1
    if not m:
        return None
    try:
        import fcntl                     # not on Windows, where only the tests import this
        node = os.path.join(DEV, "bus", "usb", "%03d" % int(_read(os.path.join(hub, "busnum"), "0")),
                            "%03d" % int(_read(os.path.join(hub, "devnum"), "0")))
        status = array.array("B", bytes(4))
        ctrl = bytearray(struct.pack(_CTRL, 0xA3, 0, 0, int(m.group(1)), 4, 1000, status.buffer_info()[0]))
        fd = os.open(node, os.O_RDWR)
        try:
            n = fcntl.ioctl(fd, USBDEVFS_CONTROL, ctrl, True)
        finally:
            os.close(fd)
    except (OSError, ValueError, ImportError):
        return None
    return bool(status[0] & PORT_CONNECTION) if n >= 2 else None


def device_at(port):
    """The USB device folder plugged into a port, or None."""
    link = os.path.join(port, "device")
    return os.path.realpath(link) if os.path.isdir(link) else None


def _usb_id(usb):
    return "%s:%s" % (_read(os.path.join(usb, "idVendor")), _read(os.path.join(usb, "idProduct")))


def _left_alone(usb):
    """Has someone turned this device off, or has a driver got it? Then it
    isn't stuck."""
    if _read(os.path.join(usb, "authorized"), "1") == "0":
        return "turned off (authorized=0)"
    for intf in glob.glob(os.path.join(usb, "*:*")):
        if _read(os.path.join(intf, "authorized"), "1") == "0":
            return "turned off (authorized=0)"
        if os.path.exists(os.path.join(intf, "driver")):
            return "has a driver"
    return None


# ---------------------------------------------------------------- bringing one back

def _hold_stop():
    """A stop waits until ports switched off are back on (at most OFF seconds)."""
    if hasattr(signal, "pthread_sigmask"):
        signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})


def _allow_stop():
    if hasattr(signal, "pthread_sigmask"):
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM})


def cycle_port(port, state):
    """Turn one port off and on: the kernel then sets up what is plugged in
    again. (On a Pi 5 the socket keeps its power: see cut_power.)"""
    switch = os.path.join(port, "disable")
    _hold_stop()
    try:
        _remember_off(state, [switch])
        try:
            _write(switch, "1")
            time.sleep(OFF)
        finally:
            _write(switch, "0")          # if this fails, "off" keeps it and step() tries again
            _remember_off(state, [])
    finally:
        _allow_stop()


def is_pi5():
    model = _read(os.path.join(SYS, "firmware", "devicetree", "base", "model")).rstrip("\0")
    return model.startswith("Raspberry Pi 5")


def _root_port(port):
    """Is port a socket on the board (a root hub port), not on an external hub?"""
    hub = os.path.basename(os.path.dirname(os.path.dirname(port)))     # usb1
    return hub.startswith("usb") and hub[3:].isdigit()


def board_ports(port):
    """The switches of every root hub port on the same USB chip as port. On a
    Pi 5 that is all four sockets (two USB 2 and one USB 3 root hub on each of
    the two controllers in the RP1 chip), and they share one power switch."""
    hub = os.path.dirname(os.path.dirname(port))                        # usbN
    chip = os.path.dirname(os.path.dirname(os.path.dirname(hub)))       # usbN -> xhci-hcd.N -> ....usb -> RP1
    ports = []
    for root in sorted(glob.glob(os.path.join(SYS, "bus", "usb", "devices", "usb*"))):
        real = os.path.realpath(root)
        if real.startswith(chip + os.sep):
            ports += sorted(glob.glob(os.path.join(real, "*-0:*", "usb*-port*", "disable")))
    return ports


def usb_disk_present():
    """Is a disk (with a medium in it) on USB, mounted or not? It could be in
    use, maybe under an encrypted or LVM volume, so USB power stays on."""
    for blk in glob.glob(os.path.join(SYS, "class", "block", "*")):
        if "/usb" in os.path.realpath(blk) and _read(os.path.join(blk, "size"), "0") != "0":
            return True
    return False


def cut_power(port, state):
    """Turn every socket off for OFF seconds. A Pi 5's sockets share one power
    switch, which only goes off once every port is off. Ports already off
    (someone switched them off) are left as they are."""
    switches = [s for s in board_ports(port) if _read(s) == "0"]
    if not switches:
        return False
    _hold_stop()
    try:
        _remember_off(state, switches)
        failed = []
        try:
            for s in switches:
                _write(s, "1")
            time.sleep(OFF)
        finally:
            for s in switches:
                try:
                    _write(s, "0")
                except OSError as exc:
                    failed.append(s)
                    log("couldn't turn %s back on: %s" % (s, exc))
            _remember_off(state, failed)
    finally:
        _allow_stop()
    return True


def reset_device(usb):
    """Reset a USB device, as usbreset does. A panel whose descriptors read
    differently afterwards is set up again as a new device, and the reset
    then reports the old one gone (ENODEV)."""
    import fcntl
    node = os.path.join(DEV, "bus", "usb", "%03d" % int(_read(os.path.join(usb, "busnum"), "0")),
                        "%03d" % int(_read(os.path.join(usb, "devnum"), "0")))
    fd = os.open(node, os.O_WRONLY)
    try:
        fcntl.ioctl(fd, USBDEVFS_RESET, 0)
    except OSError as exc:
        if exc.errno != errno.ENODEV:
            raise
    finally:
        os.close(fd)


def wait_for(name, rec, seconds):
    """The touchscreen's USB device folder once it is set up again, or None.
    Only a configured port counts: during a failed reset the old input device
    can still be there for a moment while the port reads "not attached"."""
    end = time.monotonic() + seconds
    while True:
        now = touchscreens().get(name)
        if now and now["id"] == rec["id"] and port_state(now["port"]) == "configured":
            return device_at(now["port"]) or os.path.join(SYS, "bus", "usb", "devices", name)
        if time.monotonic() >= end:
            return None
        time.sleep(0.5)


def recover(name, rec, w, state):
    """One try at bringing a touchscreen back. w is its watch record (tries,
    and whether a power cut has already failed). Returns True once it's back."""
    tries = w["tries"]
    power = (tries >= POWER_FROM_TRY and not w.get("power_failed") and is_pi5()
             and _root_port(rec["port"]) and port_connected(rec["port"]) is True
             and not usb_disk_present())
    if power and cut_power(rec["port"], state):
        how = "turned USB power off and on"
    else:
        power = False
        cycle_port(rec["port"], state)
        how = "turned its USB port off and on"
    usb = wait_for(name, rec, FOUND_WAIT)
    if usb:
        time.sleep(2)
        try:
            reset_device(usb)
        except OSError as exc:
            log("couldn't reset %s: %s" % (name, exc))
        time.sleep(1)
    back = bool(usb) and wait_for(name, rec, FOUND_WAIT) is not None
    if power and not back:
        w["power_failed"] = True             # one cut per outage if it doesn't help
    note(state, "%s on USB %s %s (%s%s; try %d)"
         % (rec["name"], name, "is back" if back else "didn't come back", how,
            ", then reset it" if usb else "", tries + 1))
    return back


# ---------------------------------------------------------------- state and the loop

def state_path():
    return os.path.join(STATE_DIR, "state.json")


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
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=1, sort_keys=True)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except OSError as exc:
        log("couldn't save %s: %s" % (path, exc))


def note(state, msg):
    log(msg)
    events = state.setdefault("events", [])
    events.append({"time": int(time.time()), "what": msg})
    del events[:-EVENTS]
    save_state(state)


def _remember_off(state, switches):
    """Ports the guard has switched off right now, saved first, so one left
    off (a stop, a failed write) is switched back on later."""
    if switches:
        state["off"] = switches
    else:
        state.pop("off", None)
    save_state(state)


def restore_ports(state):
    """Switch back on the ports the guard left off. Returns True when none is left."""
    left = []
    for s in state.get("off", []) or []:
        try:
            if _read(s) == "1":
                _write(s, "0")
                log("turned %s back on" % s)
        except OSError as exc:
            left.append(s)
            log("couldn't turn %s back on: %s" % (s, exc))
    if left != state.get("off"):
        _remember_off(state, left)
    return not left


class Guard:
    def __init__(self, state, recover_fn=recover):
        self.state = state
        self.known = state.setdefault("screens", {})
        self.watch = {}                  # name -> {"tries", "next", "power_failed"}
        self.recover = recover_fn

    def _forget(self, name, why):
        del self.known[name]
        self.watch.pop(name, None)
        log("stopped watching USB %s (%s)" % (name, why))

    def step(self, now):
        """One look. At most one try per look, so every try is judged on what
        is there right then."""
        if self.state.get("off"):
            restore_ports(self.state)
        present = touchscreens()
        changed = False
        for name, info in present.items():
            if self.known.get(name) != info:
                self.known[name] = info
                changed = True
                log("watching %s (%s) on USB %s" % (info["name"], info["id"], name))
            if self.watch.pop(name, None):
                log("%s is back" % info["name"])
        for name, rec in list(self.known.items()):
            if name in present:
                continue
            port = rec.get("port", "")
            if not os.path.isdir(port):
                self._forget(name, "its hub is gone")
                changed = True
                continue
            usb = device_at(port)
            if usb and _usb_id(usb) != rec.get("id"):
                self._forget(name, "something else is plugged in there")
                changed = True
                continue
            why = _left_alone(usb) if usb and port_state(port) in ("configured", "addressed") else None
            switch = os.path.join(port, "disable")
            if why or _read(switch) == "1" or switch in (self.state.get("off") or []):
                self.watch.pop(name, None)       # turned off on purpose, or ours to switch back on
                continue
            connected = port_connected(port)
            if connected is False or (connected is None and port_state(port) == "not attached"):
                self.watch.pop(name, None)       # unplugged
                continue
            w = self.watch.setdefault(name, {"tries": 0, "next": now + GRACE})
            if now < w["next"]:
                continue
            w["next"] = now + BACKOFF[min(w["tries"], len(BACKOFF) - 1)]
            try:
                back = self.recover(name, rec, w, self.state)
            except Exception as exc:     # noqa: BLE001 - counted as a failed try, never a tight loop
                back = False
                log("try %d for USB %s failed: %s" % (w["tries"] + 1, name, exc))
            if back:
                self.watch.pop(name, None)
            else:
                w["tries"] += 1
            changed = True
            break
        if changed:
            save_state(self.state)
        return changed


def run():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    state = load_state()
    restore_ports(state)
    guard = Guard(state)
    log("Gen OS touchscreen guard started")
    while True:
        try:
            guard.step(time.monotonic())
        except OSError as exc:
            log("error: %s" % exc)
        time.sleep(POLL)


# ---------------------------------------------------------------- install

def _systemctl(*args):
    return subprocess.run(["systemctl", *args], capture_output=True, text=True, timeout=30)


def installed():
    return os.path.isfile(UNIT)


def active():
    try:
        return _systemctl("is-active", UNIT_NAME).stdout.strip() == "active"
    except (OSError, subprocess.TimeoutExpired):
        return False


def install():
    if os.geteuid() != 0:
        print("Run it with sudo: sudo python3 %s install" % os.path.abspath(__file__))
        return 1
    if not shutil.which("systemctl"):
        print("systemd isn't running here; nothing installed")
        return 1
    os.makedirs(os.path.dirname(LIB), exist_ok=True)
    src = os.path.realpath(__file__)
    if src != os.path.realpath(LIB):
        shutil.copyfile(src, LIB + ".tmp")
        os.chmod(LIB + ".tmp", 0o644)
        os.replace(LIB + ".tmp", LIB)
    with open(UNIT + ".tmp", "w") as fh:
        fh.write(UNIT_TEXT.format(lib=LIB))
    os.chmod(UNIT + ".tmp", 0o644)
    os.replace(UNIT + ".tmp", UNIT)
    _systemctl("daemon-reload")
    _systemctl("enable", UNIT_NAME)
    r = _systemctl("restart", UNIT_NAME)
    if r.returncode != 0:
        print("The guard didn't start: %s" % (r.stderr.strip() or r.stdout.strip()))
        return 1
    print("Touchscreen guard installed and running (journalctl -u genos-touch-guard to see it).")
    print("It watches the touchscreens it sees working. To remove it: sudo python3 %s uninstall" % LIB)
    return 0


def uninstall():
    if os.geteuid() != 0:
        print("Run it with sudo: sudo python3 %s uninstall" % os.path.abspath(__file__))
        return 1
    _systemctl("disable", "--now", UNIT_NAME)
    restore_ports(load_state())          # anything a stopped guard left off
    for path in (UNIT, LIB):
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
    shutil.rmtree(STATE_DIR, ignore_errors=True)
    try:
        os.rmdir(os.path.dirname(LIB))
    except OSError:
        pass
    _systemctl("daemon-reload")
    print("Touchscreen guard removed.")
    return 0


def status():
    print("installed: %s, running: %s" % (installed(), active()))
    state = load_state()
    for name, rec in sorted(state.get("screens", {}).items()):
        print("watching %s (%s) on USB %s" % (rec.get("name"), rec.get("id"), name))
    for ev in state.get("events", [])[-5:]:
        print(time.strftime("%Y-%m-%d %H:%M", time.localtime(ev.get("time", 0))), ev.get("what"))
    return 0


def main(argv):
    action = argv[1] if len(argv) > 1 else ""
    if action == "run":
        run()
    elif action == "install":
        return install()
    elif action == "uninstall":
        return uninstall()
    elif action == "status":
        return status()
    print(__doc__.strip().splitlines()[0])
    print("usage: touch_guard.py install|uninstall|status")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
