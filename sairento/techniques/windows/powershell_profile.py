"""Windows PowerShell profile persistence ($PROFILE)."""

from __future__ import annotations

from typing import Dict, List

from ..base import SairentoTechnique, name_param, no_quotes_newlines
from ...core.models import FileStep, Param, ShellStep, Step

DEFAULT_PROFILE = r"%USERPROFILE%\Documents\WindowsPowerShell\Microsoft.PowerShell_profile.ps1"


class PowerShellProfileTechnique(SairentoTechnique):
    id = "win-powershell-profile"
    name = "PowerShell profile ($PROFILE)"
    platform = "windows"
    privilege = "user"
    difficulty = 1
    summary = (
        "Appends a marked line to the PowerShell profile so the payload runs every time "
        "PowerShell starts. The line is interpreted by PowerShell, not cmd."
    )
    params = [
        name_param(),
        Param(
            "payload",
            "Payload command",
            default=r'cmd /c echo [sairento] payload executed >> "%TEMP%\sairento-proof.txt"',
            help="PowerShell command line to run at startup (no cmd-only operators like bare &)",
            required=True,
        ),
        Param(
            "profile",
            "Profile file",
            default=DEFAULT_PROFILE,
            help=(
                "Profile path; Windows PowerShell 5.1 default shown. PowerShell 7+: "
                r"%USERPROFILE%\Documents\PowerShell\Microsoft.PowerShell_profile.ps1"
            ),
            required=True,
            identity=True,
        ),
    ]

    def extra_validate(self, params: Dict[str, str], action: str) -> List[str]:
        return no_quotes_newlines(params, ["payload", "profile"])

    def _marker(self, name: str) -> str:
        return f"# sairento:{name}"

    def _dedup_step(self, params: Dict[str, str], description: str) -> ShellStep:
        profile = params["profile"].strip()
        marker = self._marker(params["name"].strip())
        return ShellStep(
            f'findstr /v /c:"{marker}" "{profile}" > "{profile}.sairento.tmp" 2>nul '
            f'& if exist "{profile}.sairento.tmp" move /y "{profile}.sairento.tmp" "{profile}" >nul',
            description,
            ignore_error=True,
        )

    def install_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        line = f"{params['payload'].strip()} {self._marker(name)}\n"
        return [
            self._dedup_step(params, "Remove previous marked line if present"),
            FileStep(params["profile"].strip(), line, "Append marked line to profile", append=True),
        ]

    def remove_steps(self, ctx, params) -> List[Step]:
        return [self._dedup_step(params, "Remove marked line from profile")]

    def verify_steps(self, ctx, params) -> List[Step]:
        marker = self._marker(params["name"].strip())
        return [
            ShellStep(
                f'findstr /c:"{marker}" "{params["profile"].strip()}" >nul',
                "Check marker present in profile",
            )
        ]