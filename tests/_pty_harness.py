"""Testing helpers: pty-driven TUI driver (run directly or import)."""

from __future__ import annotations

import os
import pty
import select
import subprocess
import sys
import time


class PtyApp:
    def __init__(self, argv, env=None, rows=30, cols=100, cwd=None):
        master, slave = pty.openpty()
        self.master = master
        env = dict(os.environ if env is None else env)
        env.setdefault("TERM", "xterm-256color")
        self.proc = subprocess.Popen(
            argv, stdin=slave, stdout=slave, stderr=slave, env=env, close_fds=True,
            preexec_fn=os.setsid, cwd=cwd,
        )
        os.close(slave)
        self._set_size(rows, cols)

    def _set_size(self, rows, cols):
        import fcntl
        import struct
        import termios

        fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def drain(self, wait=0.4):
        data = b""
        end = time.time() + wait
        while time.time() < end:
            r, _, _ = select.select([self.master], [], [], 0.05)
            if r:
                try:
                    chunk = os.read(self.master, 65536)
                except OSError:
                    break
                if not chunk:
                    break
                data += chunk
                end = time.time() + 0.15
        return data.decode("utf-8", "replace")

    def send(self, keys: str, wait=0.35):
        os.write(self.master, keys.encode())
        return self.drain(wait)

    def wait(self, timeout=5):
        end = time.time() + timeout
        while time.time() < end:
            if self.proc.poll() is not None:
                return self.proc.returncode
            time.sleep(0.05)
        self.proc.kill()
        return None

    def close(self):
        try:
            os.close(self.master)
        except OSError:
            pass
        if self.proc.poll() is None:
            self.proc.kill()


def main():
    app = PtyApp([sys.executable, "-m", "sairento", "tui"])
    out = app.drain(1.0)
    print("initial contains title:", "SAIRENTO-STEP" in out)
    out = app.send("q", 0.4)
    print("exit code:", app.wait())
    app.close()


if __name__ == "__main__":
    main()
