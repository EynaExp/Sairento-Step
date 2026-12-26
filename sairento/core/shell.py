"""Shell quoting helpers shared by techniques and the script generator."""

from __future__ import annotations

import base64
import re
import shlex


def shq(value: str) -> str:
    """Quote a value for a POSIX shell."""
    return shlex.quote(value)


def sh_path(path: str) -> str:
    """Quote a path for bash, preserving ~ / $HOME expansion at runtime."""
    if path in ("$HOME", "~"):
        return '"$HOME"'
    for prefix in ("$HOME/", "~/"):
        if path.startswith(prefix):
            rest = path[len(prefix):]
            if not rest:
                return '"$HOME"'
            return '"$HOME"/' + shlex.quote(rest)
    return shlex.quote(path)


def cmd_q(path: str) -> str:
    """Quote a Windows cmd path/value."""
    return '"' + path.replace('"', '""') + '"'


def sed_pattern(value: str) -> str:
    """Escape a literal string for use inside a sed /regex/ address."""
    return re.sub(r"([.\[\]\\*^$/])", r"\\\1", value)


def ps_quote(value: str) -> str:
    """Quote a string literal for PowerShell single-quoted syntax."""
    return "'" + value.replace("'", "''") + "'"


def ps_encoded_command(script: str) -> str:
    """Encode a PowerShell script for powershell -EncodedCommand."""
    data = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    return "powershell -NoProfile -ExecutionPolicy Bypass -EncodedCommand " + data


def bash_escape_unquoted_heredoc(value: str) -> str:
    """Escape literal text that will live inside an unquoted heredoc."""
    return value.replace("\\", "\\\\").replace("$", "\\$").replace("`", "\\`")
