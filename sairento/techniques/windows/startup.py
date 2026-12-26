"""Windows Startup folder technique."""

from __future__ import annotations

from typing import List

from ..base import SairentoTechnique, WINDOWS_DEMO_PAYLOAD, name_param, payload_param
from ...core.models import FileStep, RemoveFileStep, ShellStep, Step


class StartupFolderTechnique(SairentoTechnique):
    id = "win-startup-folder"
    name = "Startup folder launcher"
    platform = "windows"
    privilege = "user"
    difficulty = 1
    summary = "Drops a .cmd launcher into the current user's Startup folder so it runs at logon."
    params = [name_param(), payload_param(WINDOWS_DEMO_PAYLOAD)]

    def _launcher(self, name: str) -> str:
        return f"%APPDATA%\\Microsoft\\Windows\\Start Menu\\Programs\\Startup\\{name}.cmd"

    def install_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        content = f"@echo off\r\n{params['payload']}\r\n"
        return [FileStep(self._launcher(name), content, "Write Startup folder launcher")]

    def remove_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        return [RemoveFileStep(self._launcher(name), "Remove Startup folder launcher")]

    def verify_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        return [
            ShellStep(
                f'if exist "{self._launcher(name)}" (exit /b 0) else (exit /b 1)',
                "Check Startup folder launcher",
            )
        ]
