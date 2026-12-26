"""Runtime context: host platform, privileges, paths and shell execution."""

from __future__ import annotations

import getpass
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple


def _detect_platform() -> str:
    if os.name == "nt" or sys.platform == "win32":
        return "windows"
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform == "darwin":
        return "darwin"
    return sys.platform


def _is_privileged(platform: str) -> bool:
    if platform == "windows":
        try:
            import ctypes

            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    try:
        return os.geteuid() == 0
    except AttributeError:
        return False


def _default_state_dir(platform: str, home: str, env: Dict[str, str]) -> str:
    override = env.get("SAIRENTO_STATE_DIR")
    if override:
        return override
    if platform == "windows":
        base = env.get("LOCALAPPDATA") or os.path.join(home, "AppData", "Local")
        return os.path.join(base, "Sairento")
    base = env.get("XDG_STATE_HOME") or os.path.join(home, ".local", "state")
    return os.path.join(base, "sairento")


@dataclass
class Context:
    platform: str
    home: str
    user: str
    is_privileged: bool
    env: Dict[str, str] = field(default_factory=dict)
    state_dir: str = ""
    cwd: str = ""

    @classmethod
    def detect(cls) -> "Context":
        platform = _detect_platform()
        env = dict(os.environ)
        home = env.get("SAIRENTO_HOME") or os.path.expanduser("~")
        if env.get("SAIRENTO_HOME"):
            env["HOME"] = home
        try:
            user = getpass.getuser()
        except Exception:
            user = env.get("USER") or env.get("USERNAME") or "unknown"
        try:
            cwd = os.getcwd()
        except OSError:
            cwd = home
        return cls(
            platform=platform,
            home=home,
            user=user,
            is_privileged=_is_privileged(platform),
            env=env,
            state_dir=_default_state_dir(platform, home, env),
            cwd=cwd,
        )

    def expand(self, path: str) -> str:
        """Expand ~, $HOME and %VAR% tokens against this context."""
        value = path
        if value == "~" or value.startswith("~/"):
            value = self.home + value[1:]
        value = value.replace("${HOME}", self.home).replace("$HOME", self.home)

        def repl(match: "re.Match[str]") -> str:
            name = match.group(1)
            for candidate in (name, name.upper(), name.lower()):
                if candidate in self.env:
                    return self.env[candidate]
            return match.group(0)

        return re.sub(r"%([A-Za-z_][A-Za-z0-9_]*)%", repl, value)

    def run_shell(self, command: str, timeout: int = 60) -> Tuple[int, str]:
        """Run a shell command and return (exit_code, combined_output)."""
        if self.platform == "windows":
            argv = ["cmd", "/d", "/c", command]
        else:
            shell = "/bin/bash" if os.path.exists("/bin/bash") else "/bin/sh"
            argv = [shell, "-c", command]
        try:
            proc = subprocess.run(
                argv,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=self.env,
                timeout=timeout,
            )
            output = (proc.stdout or "") + (proc.stderr or "")
            return proc.returncode, output.strip()
        except subprocess.TimeoutExpired:
            return 124, f"command timed out after {timeout}s"
        except OSError as exc:
            return 127, str(exc)

    @property
    def privilege_label(self) -> str:
        if self.platform == "windows":
            return "ADMIN" if self.is_privileged else "USER"
        return "ROOT" if self.is_privileged else "USER"

    @property
    def can_manage(self) -> bool:
        return self.is_privileged
