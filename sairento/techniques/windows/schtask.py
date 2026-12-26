"""Windows Scheduled Task technique."""

from __future__ import annotations

from typing import Dict, List

from ..base import (
    SairentoTechnique,
    WINDOWS_DEMO_PAYLOAD,
    name_param,
    no_quotes_newlines,
    payload_param,
    yes_no_errors,
)
from ...core.models import FileStep, Param, RemoveFileStep, ShellStep, Step


class SchtaskTechnique(SairentoTechnique):
    id = "win-schtask"
    name = "Scheduled Task (At logon)"
    platform = "windows"
    privilege = "user"
    difficulty = 2
    summary = (
        "Creates a Scheduled Task that launches a wrapper script at user logon, or with "
        "run_as_system=yes runs the payload directly as SYSTEM (requires Administrator)."
    )
    params = [
        name_param(),
        payload_param(WINDOWS_DEMO_PAYLOAD),
        Param(
            "run_as_system",
            "Run as SYSTEM",
            default="no",
            help="yes/no - create an ONLOGON task running as SYSTEM with highest privileges (needs admin)",
        ),
    ]

    def _wrapper(self, name: str) -> str:
        return f"%LOCALAPPDATA%\\Sairento\\{name}.cmd"

    def _task(self, name: str) -> str:
        return f"Sairento-{name}"

    def extra_validate(self, params: Dict[str, str], action: str) -> List[str]:
        errors = yes_no_errors(params, ["run_as_system"])
        if action == "install" and (params.get("run_as_system") or "").strip().lower() == "yes":
            errors.extend(no_quotes_newlines(params, ["payload"]))
        return errors

    def install_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        task = self._task(name)
        if (params.get("run_as_system") or "no").strip().lower() == "yes":
            payload = params["payload"]
            return [
                ShellStep(
                    f'schtasks /Create /TN "{task}" /TR "\\"{payload}\\"" /SC ONLOGON '
                    "/RU SYSTEM /RL HIGHEST /F",
                    "Create SYSTEM logon scheduled task",
                )
            ]
        wrapper = self._wrapper(name)
        content = f"@echo off\r\n{params['payload']}\r\n"
        return [
            FileStep(wrapper, content, "Write launcher script"),
            ShellStep(
                f'schtasks /Create /TN "{task}" /TR "{wrapper}" /SC ONLOGON /F',
                "Create logon scheduled task",
            ),
        ]

    def remove_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        return [
            ShellStep(
                f'schtasks /Delete /TN "{self._task(name)}" /F >nul 2>&1',
                "Delete scheduled task",
                ignore_error=True,
            ),
            RemoveFileStep(self._wrapper(name), "Remove launcher script"),
        ]

    def verify_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        return [ShellStep(f'schtasks /Query /TN "{self._task(name)}" >nul 2>&1', "Query scheduled task")]
