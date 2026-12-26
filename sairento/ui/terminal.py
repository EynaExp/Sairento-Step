"""Cross-platform raw terminal handling for the ANSI TUI (stdlib only)."""

from __future__ import annotations

import codecs
import os
import re
import select
import shutil
import sys

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*(?:\x07|\x1b\\)")


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text)


def visible_len(text: str) -> int:
    return len(strip_ansi(text))


def clip_plain(text: str, width: int) -> str:
    """Clip plain text to width, adding an ellipsis when truncated."""
    if width <= 0:
        return ""
    if len(text) <= width:
        return text
    if width == 1:
        return "…"
    return text[: width - 1] + "…"


def pad_plain(text: str, width: int) -> str:
    return clip_plain(text, width) + " " * max(0, width - len(clip_plain(text, width)))


def copy_to_clipboard(text: str) -> str:
    """Copy text to the desktop clipboard; returns the mechanism used.

    Tries native clipboard tools first, then falls back to OSC 52 which works
    in most modern terminals over SSH as well.
    """
    import base64
    import subprocess

    candidates = []
    if sys.platform == "darwin":
        candidates.append(["pbcopy"])
    candidates.extend(
        [
            ["wl-copy"],
            ["xclip", "-selection", "clipboard"],
            ["xsel", "--clipboard", "--input"],
        ]
    )
    for cmd in candidates:
        exe = shutil.which(cmd[0])
        if not exe:
            continue
        try:
            proc = subprocess.run(
                [exe] + cmd[1:],
                input=text.encode("utf-8"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=2,
            )
            if proc.returncode == 0:
                return cmd[0]
        except Exception:
            pass
    payload = base64.b64encode(text.encode("utf-8")).decode("ascii")
    try:
        sys.stdout.write(f"\x1b]52;c;{payload}\x07")
        sys.stdout.flush()
    except Exception:
        pass
    return "OSC 52"


def truncate_ansi(text: str, width: int) -> str:
    if width <= 0:
        return ""
    if visible_len(text) <= width:
        return text
    out = []
    vis = 0
    i = 0
    n = len(text)
    while i < n and vis < width:
        m = ANSI_RE.match(text, i)
        if m:
            out.append(m.group(0))
            i = m.end()
            continue
        ch = text[i]
        if ch in "\r\n":
            break
        out.append(ch)
        vis += 1
        i += 1
    result = "".join(out) + "\x1b[0m"
    return result


def pad_ansi(text: str, width: int) -> str:
    clipped = truncate_ansi(text, width)
    return clipped + " " * max(0, width - visible_len(clipped))


def wrap_plain(text: str, width: int):
    """Word-wrap plain text into lines of at most width chars."""
    if width <= 4:
        return [text]
    import textwrap

    lines = []
    for paragraph in str(text).splitlines() or [""]:
        if not paragraph:
            lines.append("")
            continue
        lines.extend(textwrap.wrap(paragraph, width=width, break_long_words=True, break_on_hyphens=False) or [""])
    return lines


class Terminal:
    def __init__(self) -> None:
        self._old_attrs = None
        self._active = False

    def enter(self) -> None:
        if os.name == "nt":
            self._enable_windows_vt()
        else:
            import termios

            fd = sys.stdin.fileno()
            self._old_attrs = termios.tcgetattr(fd)
            attrs = termios.tcgetattr(fd)
            attrs[3] = attrs[3] & ~(termios.ICANON | termios.ECHO)
            attrs[6][termios.VMIN] = 1
            attrs[6][termios.VTIME] = 0
            termios.tcsetattr(fd, termios.TCSADRAIN, attrs)
        mouse = "" if os.name == "nt" else "\x1b[?1000h\x1b[?1006h"
        self.write(f"\x1b[?1049h\x1b[?25l{mouse}\x1b[2J\x1b[H")
        self._active = True

    def leave(self) -> None:
        if not self._active:
            return
        try:
            mouse = "" if os.name == "nt" else "\x1b[?1006l\x1b[?1000l"
            self.write(f"\x1b[0m{mouse}\x1b[?25h\x1b[?1049l")
        finally:
            if self._old_attrs is not None:
                try:
                    import termios

                    termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, self._old_attrs)
                except Exception:
                    pass
                self._old_attrs = None
            self._active = False

    @staticmethod
    def _enable_windows_vt() -> None:
        try:
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.windll.kernel32
            handle = kernel32.GetStdHandle(-11)
            mode = wintypes.DWORD()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                kernel32.SetConsoleMode(handle, mode.value | 0x0004)
        except Exception:
            pass

    @staticmethod
    def write(data: str) -> None:
        try:
            sys.stdout.write(data)
            sys.stdout.flush()
        except UnicodeEncodeError:
            enc = getattr(sys.stdout, "encoding", None) or "ascii"
            sys.stdout.write(data.encode(enc, "replace").decode(enc))
            sys.stdout.flush()

    @staticmethod
    def size():
        size = shutil.get_terminal_size((100, 30))
        return max(40, size.columns), max(14, size.lines)

    def read_key(self) -> str:
        if os.name == "nt":
            return self._read_key_windows()
        return self._read_key_posix()

    def _read_key_posix(self) -> str:
        fd = sys.stdin.fileno()
        decoder = codecs.getincrementaldecoder("utf-8")("replace")

        def read_char() -> str:
            while True:
                raw = os.read(fd, 1)
                if not raw:
                    return ""
                ch = decoder.decode(raw)
                if ch:
                    return ch

        ch = read_char()
        if ch == "\x1b":
            seq = ""
            while len(seq) < 40:
                ready, _, _ = select.select([fd], [], [], 0.025)
                if not ready:
                    break
                nxt = read_char()
                if not nxt:
                    break
                seq += nxt
                if nxt.isalpha() or nxt == "~":
                    break
            if seq.startswith("[<"):
                m = re.match(r"\[<(\d+);(\d+);(\d+)([Mm])", seq)
                if m:
                    btn, x, y, kind = m.group(1), m.group(2), m.group(3), m.group(4)
                    if kind == "M":
                        return f"MOUSE:{btn}:{x}:{y}"
                    return "UNKNOWN"
            if seq.startswith("[") or seq.startswith("O"):
                code = seq[1:]
                mapping = {
                    "A": "UP", "B": "DOWN", "C": "RIGHT", "D": "LEFT",
                    "H": "HOME", "F": "END", "Z": "SHIFT_TAB",
                    "5~": "PGUP", "6~": "PGDOWN", "1~": "HOME", "4~": "END",
                }
                return mapping.get(code, "UNKNOWN")
            return "ESC"
        return self._normalize(ch)

    def _read_key_windows(self) -> str:
        import msvcrt

        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            ch2 = msvcrt.getwch()
            mapping = {
                "H": "UP", "P": "DOWN", "K": "LEFT", "M": "RIGHT",
                "G": "HOME", "O": "END", "I": "PGUP", "Q": "PGDOWN",
            }
            return mapping.get(ch2, "UNKNOWN")
        return self._normalize(ch)

    @staticmethod
    def _normalize(ch: str) -> str:
        if ch in ("\r", "\n"):
            return "ENTER"
        if ch == "\t":
            return "TAB"
        if ch in ("\x7f", "\x08"):
            return "BACKSPACE"
        if ch == "\x03":
            return "CTRL_C"
        if ch == "\x15":
            return "CTRL_U"
        return ch
