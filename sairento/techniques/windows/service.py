"""Windows service creation persistence."""

from __future__ import annotations

from typing import Dict, List

from ..base import SairentoTechnique, name_param, no_quotes_newlines, payload_param
from ...core.models import Param, ShellStep, Step


class ServiceTechnique(SairentoTechnique):
    id = "win-service"
    name = "Service Creation (HKLM)"
    platform = "windows"
    privilege = "admin"
    difficulty = 3
    summary = "Creates an auto-start Windows service running the payload executable as LocalSystem."
    params = [
        name_param(),
        Param(
            "display_name",
            "Display name",
            default="Sairento Persistence Service",
            help="Service display name (defaults to the service name when empty)",
        ),
        payload_param(r"C:\Tools\payload.exe"),
    ]

    def extra_validate(self, params: Dict[str, str], action: str) -> List[str]:
        errors = no_quotes_newlines(params, ["payload", "display_name"])
        return errors

    def install_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        display = (params.get("display_name") or "").strip() or name
        payload = params["payload"]
        return [
            ShellStep(
                f'sc create "{name}" binPath= "\\"{payload}\\"" start= auto DisplayName= "{display}"',
                "Create auto-start service",
            )
        ]

    def remove_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        return [
            ShellStep(f'sc stop "{name}" >nul 2>&1', "Stop service", ignore_error=True),
            ShellStep(f'sc delete "{name}" >nul 2>&1', "Delete service", ignore_error=True),
        ]

    def verify_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        return [ShellStep(f'sc qc "{name}" >nul 2>&1', "Query service configuration")]
