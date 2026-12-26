"""Linux /etc/profile.d technique."""

from __future__ import annotations

from typing import Dict, List

from ..base import LINUX_DEMO_PAYLOAD, SairentoTechnique, name_param, payload_param
from ...core.models import FileStep, RemoveFileStep, ShellStep, Step


class ProfileDTechnique(SairentoTechnique):
    id = "linux-profile-d"
    name = "Profile.d script (root)"
    platform = "linux"
    privilege = "root"
    difficulty = 2
    summary = "Drops a script in /etc/profile.d that runs the payload on every login shell for all users."
    params = [
        name_param(),
        payload_param(LINUX_DEMO_PAYLOAD),
    ]

    def _path(self, name: str) -> str:
        return f"/etc/profile.d/sairento-{name}.sh"

    def install_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        content = (
            f"# >>> sairento:{name} >>>\n"
            f"{params['payload']}\n"
            f"# <<< sairento:{name} <<<\n"
        )
        return [FileStep(self._path(name), content, "Write /etc/profile.d script", mode=0o644)]

    def remove_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        return [RemoveFileStep(self._path(name), "Remove /etc/profile.d script")]

    def verify_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        return [ShellStep(f"test -f '/etc/profile.d/sairento-{name}.sh'", "Check profile.d script exists")]
