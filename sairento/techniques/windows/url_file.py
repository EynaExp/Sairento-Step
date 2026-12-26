"""Windows .url Internet shortcut file creation."""

from __future__ import annotations

from typing import Dict, List

from ..base import SairentoTechnique, name_param, no_quotes_newlines, payload_param
from ...core.models import FileStep, Param, RemoveFileStep, ShellStep, Step


class UrlFileTechnique(SairentoTechnique):
    id = "win-url-file"
    name = "URL File Creation"
    platform = "windows"
    privilege = "user"
    difficulty = 1
    summary = (
        "Writes a .url Internet shortcut pointing at a URL or local executable. "
        "Execute it with: rundll32 url.dll,OpenURL \"<path>.url\"."
    )
    params = [
        name_param(),
        payload_param(r"C:\Windows\Temp\payload.exe"),
        Param(
            "save_path",
            "Save .url path",
            default=r"%TEMP%\sairento.url",
            help="Path of the .url file to create, e.g. %TEMP%\\shortcut.url or C:\\Test.url",
            required=True,
            identity=True,
        ),
    ]

    def extra_validate(self, params: Dict[str, str], action: str) -> List[str]:
        errors: List[str] = []
        for key in ("payload", "save_path"):
            value = params.get(key, "") or ""
            if any(ch in value for ch in ("\n", "\r", "\x00")):
                errors.append(f"parameter '{key}' must not contain newlines or NUL bytes")
        errors.extend(no_quotes_newlines(params, ["save_path"]))
        return errors

    def _content(self, params: Dict[str, str]) -> str:
        target_url = params["payload"].replace("\\", "/")
        return f"[InternetShortcut]\r\nURL={target_url}\r\n"

    def install_steps(self, ctx, params) -> List[Step]:
        save_path = params["save_path"].strip()
        return [
            FileStep(save_path, self._content(params), "Write .url shortcut"),
        ]

    def remove_steps(self, ctx, params) -> List[Step]:
        return [RemoveFileStep(params["save_path"].strip(), "Remove .url shortcut")]

    def verify_steps(self, ctx, params) -> List[Step]:
        path = params["save_path"].strip()
        return [
            ShellStep(f'if exist "{path}" (exit /b 0) else (exit /b 1)', "Check .url shortcut exists")
        ]
