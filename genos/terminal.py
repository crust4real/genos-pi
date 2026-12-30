"""Gen Terminal: shell sessions streamed to the web UI.

On Linux each session is a real pseudo-terminal running your login shell
(sudo prompts, Python, ssh and other line-based programs work; full-screen
programs such as nano or htop need a desktop terminal). On a PC it falls back
to a piped shell so the interface can be previewed.
"""
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid

MAX_SESSIONS = 4
BUFFER_LIMIT = 512 * 1024
IS_LINUX = sys.platform.startswith("linux")


class Session:
    def __init__(self):
        self.id = uuid.uuid4().hex
        self.buf = bytearray()
        self.start = 0          # absolute offset of buf[0]
        self.alive = True
        self.cond = threading.Condition()
        self.touched = time.time()
        home = os.path.expanduser("~")
        import session
        env = dict(session.session_env(), TERM="dumb", PAGER="cat", GIT_PAGER="cat", COLUMNS="100", LINES="40")
        if IS_LINUX:
            import pty
            shell = os.environ.get("SHELL") or shutil.which("bash") or "/bin/sh"
            pid, fd = pty.fork()
            if pid == 0:  # child
                os.chdir(home)
                os.execvpe(shell, [shell, "-i"], env)
            self.pid, self.fd, self.proc = pid, fd, None
        else:
            self.proc = subprocess.Popen(["cmd.exe", "/Q"], cwd=home, env=env, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
            self.pid, self.fd = self.proc.pid, None
        threading.Thread(target=self._pump, daemon=True).start()

    def _read(self):
        if self.fd is not None:
            try:
                return os.read(self.fd, 4096)
            except OSError:
                return b""
        return self.proc.stdout.read1(4096) if hasattr(self.proc.stdout, "read1") else self.proc.stdout.read(1)

    def _pump(self):
        while True:
            data = self._read()
            with self.cond:
                if not data:
                    self.alive = False
                    self.cond.notify_all()
                    if self.fd is not None:
                        try:
                            os.waitpid(self.pid, 0)  # reap the shell
                        except OSError:
                            pass
                    return
                self.buf += data
                if len(self.buf) > BUFFER_LIMIT:
                    cut = len(self.buf) - BUFFER_LIMIT
                    del self.buf[:cut]
                    self.start += cut
                self.cond.notify_all()

    def read(self, offset, timeout=20.0):
        self.touched = time.time()
        end = time.time() + timeout
        with self.cond:
            while self.alive and offset >= self.start + len(self.buf) and time.time() < end:
                self.cond.wait(end - time.time())
            offset = max(offset, self.start)
            data = bytes(self.buf[offset - self.start:])
            return data, offset + len(data), self.alive

    def write(self, data):
        self.touched = time.time()
        if self.fd is not None:
            os.write(self.fd, data)
        else:
            if data == b"\x03":
                return  # no Ctrl+C for the piped preview shell
            self.proc.stdin.write(data.replace(b"\n", b"\r\n"))
            self.proc.stdin.flush()

    def close(self):
        try:
            if self.fd is not None:
                os.kill(self.pid, signal.SIGHUP)
                os.close(self.fd)
                os.waitpid(self.pid, os.WNOHANG)
            else:
                self.proc.kill()
        except OSError:
            pass
        self.alive = False


_sessions = {}
_lock = threading.Lock()


def start():
    with _lock:
        for sid, s in list(_sessions.items()):  # drop dead or abandoned sessions
            if not s.alive or time.time() - s.touched > 3600:
                s.close()
                del _sessions[sid]
        if len(_sessions) >= MAX_SESSIONS:
            oldest = min(_sessions.values(), key=lambda s: s.touched)
            oldest.close()
            del _sessions[oldest.id]
        s = Session()
        _sessions[s.id] = s
        return s.id


def get(sid):
    return _sessions.get(sid)


def close(sid):
    with _lock:
        s = _sessions.pop(sid, None)
    if s:
        s.close()
