"""Linux shell rc file persistence."""

from __future__ import annotations

from typing import Dict, List

from ..base import LINUX_DEMO_PAYLOAD, SairentoTechnique, name_param, payload_param
from ...core.models import FileStep, Param, RemoveBlockStep, ShellStep, Step

RC_BAD_CHARS = ('"', "`", "\n", "\r")


class ShellRcTechnique(SairentoTechnique):
    id = "linux-shell-rc"
    name = "Shell rc file (~/.bashrc)"
    platform = "linux"
    privilege = "user"
    difficulty = 1
    summary = "Appends a marked block to a shell rc file so the payload runs whenever a shell starts."
    params = [
        name_param(),
        payload_param(LINUX_DEMO_PAYLOAD),
        Param(
            "rcfile",
            "Shell rc file",
            default="$HOME/.bashrc",
            help="Target file, e.g. $HOME/.bashrc, $HOME/.profile, $HOME/.zshrc",
            required=True,
            identity=True,
        ),
    ]

    def extra_validate(self, params: Dict[str, str], action: str) -> List[str]:
        rcfile = params.get("rcfile", "") or ""
        if any(ch in rcfile for ch in RC_BAD_CHARS):
            return ["parameter 'rcfile' must not contain quotes, backticks or newlines"]
        return []

    def _markers(self, name: str):
        return f"# >>> sairento:{name} >>>", f"# <<< sairento:{name} <<<"

    def install_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        start, end = self._markers(name)
        rcfile = params["rcfile"].strip()
        block = f"\n{start}\n{params['payload']}\n{end}\n"
        return [
            RemoveBlockStep(rcfile, start, end, "Remove previous block if present"),
            FileStep(rcfile, block, "Append marked block to shell rc file", append=True),
        ]

    def remove_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        start, end = self._markers(name)
        return [RemoveBlockStep(params["rcfile"].strip(), start, end, "Remove block from shell rc file")]

    def verify_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        start, _ = self._markers(name)
        return [
            ShellStep(
                f"grep -F -- '{start}' \"{params['rcfile'].strip()}\" >/dev/null 2>&1",
                "Check marker present in shell rc file",
            )
        ]
