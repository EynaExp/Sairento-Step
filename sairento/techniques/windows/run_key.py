"""Windows Registry Run key techniques (HKCU and HKLM)."""

from __future__ import annotations

from typing import List

from ..base import SairentoTechnique, WINDOWS_DEMO_PAYLOAD, name_param, payload_param
from ...core.models import FileStep, RemoveFileStep, ShellStep, Step

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


class _RunKeyBase(SairentoTechnique):
    platform = "windows"
    hive = "HKCU"
    privilege = "user"
    scope = "current user"
    base_env = "%LOCALAPPDATA%"
    params = [name_param(), payload_param(WINDOWS_DEMO_PAYLOAD)]

    def _wrapper(self, name: str) -> str:
        return f"{self.base_env}\\Sairento\\{name}.cmd"

    def _content(self, payload: str) -> str:
        return f"@echo off\r\n{payload}\r\n"

    def install_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        wrapper = self._wrapper(name)
        return [
            FileStep(wrapper, self._content(params["payload"]), "Write launcher script"),
            ShellStep(
                f'reg add "{self.hive}\\{RUN_KEY}" /v "{name}" /t REG_SZ /d "{wrapper}" /f',
                "Create Run key value",
            ),
        ]

    def remove_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        return [
            ShellStep(
                f'reg delete "{self.hive}\\{RUN_KEY}" /v "{name}" /f >nul 2>&1',
                "Delete Run key value",
                ignore_error=True,
            ),
            RemoveFileStep(self._wrapper(name), "Remove launcher script"),
        ]

    def verify_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        return [
            ShellStep(f'reg query "{self.hive}\\{RUN_KEY}" /v "{name}" >nul 2>&1', "Query Run key value")
        ]


class RunKeyHkcuTechnique(_RunKeyBase):
    id = "win-run-hkcu"
    name = "Registry Run key (HKCU)"
    difficulty = 1
    summary = "Adds an HKCU Run value that launches a wrapper script when the current user logs on."


class RunKeyHklmTechnique(_RunKeyBase):
    id = "win-run-hklm"
    name = "Registry Run key (HKLM)"
    privilege = "admin"
    difficulty = 2
    hive = "HKLM"
    scope = "all users"
    base_env = "%ProgramData%"
    summary = "Adds an HKLM Run value that launches a wrapper script for every user at logon (admin)."
