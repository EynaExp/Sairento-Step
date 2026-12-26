"""Linux cron techniques: user crontab and /etc/cron.d."""

from __future__ import annotations

import re
from typing import Dict, List

from ..base import LINUX_DEMO_PAYLOAD, SairentoTechnique, name_param, payload_param
from ...core.models import FileStep, Param, RemoveFileStep, ShellStep, Step

SCHEDULE_RE = re.compile(r"^(@(reboot|yearly|annually|monthly|weekly|daily|midnight|hourly)|([0-9*/,:-]+\s+){4}[0-9*/,:-]+)$")
USER_RE = re.compile(r"^[a-z_][a-z0-9_-]{0,31}$")


class CronUserTechnique(SairentoTechnique):
    id = "linux-cron-user"
    name = "Cron @reboot (user crontab)"
    platform = "linux"
    privilege = "user"
    difficulty = 1
    summary = "Adds a marked @reboot entry to the current user's crontab that runs a wrapper script."
    params = [
        name_param(),
        payload_param(LINUX_DEMO_PAYLOAD),
        Param("schedule", "Cron schedule", default="@reboot", help="Cron expression; @reboot by default", required=True),
    ]

    WRAPPER = "$HOME/.local/share/sairento/{name}.sh"

    def extra_validate(self, params: Dict[str, str], action: str) -> List[str]:
        if action == "install" and not SCHEDULE_RE.match((params.get("schedule") or "").strip()):
            return ["parameter 'schedule' must be '@reboot' or a 5-field cron expression"]
        return []

    def _markers(self, name: str):
        return f"# >>> sairento:{name} >>>", f"# <<< sairento:{name} <<<"

    def install_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        start, end = self._markers(name)
        wrapper = self.WRAPPER.format(name=name)
        content = f"#!/usr/bin/env bash\n# Sairento-Step wrapper: {name}\n{params['payload']}\n"
        cron_line = f'{params["schedule"].strip()} "$HOME/.local/share/sairento/{name}.sh" # sairento:{name}'
        install_cmd = (
            "( crontab -l 2>/dev/null | sed '/" + start.replace("/", "\\/") + "/,/" + end.replace("/", "\\/") + "/d'; "
            "printf '%s\\n' '" + start + "' \"" + cron_line.replace('"', '\\"') + "\" '" + end + "' ) | crontab -"
        )
        return [
            FileStep(wrapper, content, "Write cron wrapper script", mode=0o755),
            ShellStep(install_cmd, "Install crontab entry"),
        ]

    def remove_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        start, end = self._markers(name)
        remove_cmd = (
            "( crontab -l 2>/dev/null | sed '/" + start.replace("/", "\\/") + "/,/" + end.replace("/", "\\/") + "/d' ) | crontab -"
        )
        return [
            ShellStep(remove_cmd, "Remove crontab entry"),
            RemoveFileStep(self.WRAPPER.format(name=name), "Remove cron wrapper script"),
        ]

    def verify_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        start, _ = self._markers(name)
        return [ShellStep(f"crontab -l 2>/dev/null | grep -F -- '{start}' >/dev/null", "Check crontab entry")]


class CronSystemTechnique(SairentoTechnique):
    id = "linux-cron-system"
    name = "Cron /etc/cron.d (root)"
    platform = "linux"
    privilege = "root"
    difficulty = 2
    summary = "Writes a system cron file in /etc/cron.d plus a root-owned wrapper in /usr/local/lib/sairento."
    params = [
        name_param(),
        payload_param(LINUX_DEMO_PAYLOAD),
        Param("schedule", "Cron schedule", default="@reboot", help="Cron expression; @reboot by default", required=True),
        Param("user", "Run as user", default="root", help="User field in /etc/cron.d entry", required=True),
    ]

    def extra_validate(self, params: Dict[str, str], action: str) -> List[str]:
        if action != "install":
            return []
        errors: List[str] = []
        if not SCHEDULE_RE.match((params.get("schedule") or "").strip()):
            errors.append("parameter 'schedule' must be '@reboot' or a 5-field cron expression")
        if not USER_RE.match((params.get("user") or "").strip()):
            errors.append("parameter 'user' is not a valid Linux username")
        return errors

    def install_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        wrapper = f"/usr/local/lib/sairento/{name}.sh"
        cron_file = f"/etc/cron.d/sairento-{name}"
        wrapper_content = f"#!/usr/bin/env bash\n# Sairento-Step wrapper: {name}\n{params['payload']}\n"
        cron_content = (
            f"# Sairento-Step managed: {name}\n"
            f"{params['schedule'].strip()} {params['user'].strip()} /bin/bash {wrapper} >/dev/null 2>&1\n"
        )
        return [
            FileStep(wrapper, wrapper_content, "Write root wrapper script", mode=0o755),
            FileStep(cron_file, cron_content, "Write /etc/cron.d entry", mode=0o644),
        ]

    def remove_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        return [
            RemoveFileStep(f"/etc/cron.d/sairento-{name}", "Remove /etc/cron.d entry"),
            RemoveFileStep(f"/usr/local/lib/sairento/{name}.sh", "Remove root wrapper script"),
        ]

    def verify_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        return [
            ShellStep(
                f"test -f '/etc/cron.d/sairento-{name}' && grep -F 'Sairento-Step managed: {name}' '/etc/cron.d/sairento-{name}' >/dev/null",
                "Check /etc/cron.d entry",
            )
        ]
