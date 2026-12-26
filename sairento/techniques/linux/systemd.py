"""Linux systemd techniques: system and user services."""

from __future__ import annotations

from typing import Dict, List

from ..base import LINUX_DEMO_PAYLOAD, SairentoTechnique, name_param, payload_param
from ...core.models import FileStep, Param, RemoveFileStep, ShellStep, Step


class SystemdSystemTechnique(SairentoTechnique):
    id = "linux-systemd-system"
    name = "Systemd system service (root)"
    platform = "linux"
    privilege = "root"
    difficulty = 2
    summary = "Creates and enables a system-wide systemd service that runs the payload as root on boot."
    params = [
        name_param(),
        payload_param(LINUX_DEMO_PAYLOAD),
        Param("description", "Unit description", default="System helper service", required=False),
    ]

    def _paths(self, name: str):
        return f"/usr/local/lib/sairento/{name}.sh", f"/etc/systemd/system/sairento-{name}.service"

    def _unit(self, name: str, description: str, wrapper: str) -> str:
        description = description.replace("\n", " ").strip() or "System helper service"
        return (
            "[Unit]\n"
            f"Description={description}\n"
            "After=multi-user.target\n"
            "\n"
            "[Service]\n"
            "Type=simple\n"
            f"ExecStart=/bin/bash {wrapper}\n"
            "Restart=always\n"
            "RestartSec=5\n"
            "\n"
            "[Install]\n"
            "WantedBy=multi-user.target\n"
        )

    def install_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        wrapper, unit_path = self._paths(name)
        unit_name = f"sairento-{name}.service"
        wrapper_content = f"#!/usr/bin/env bash\n# Sairento-Step wrapper: {name}\n{params['payload']}\n"
        return [
            FileStep(wrapper, wrapper_content, "Write service wrapper", mode=0o755),
            FileStep(unit_path, self._unit(name, params.get("description", ""), wrapper), "Write systemd unit", mode=0o644),
            ShellStep("systemctl daemon-reload", "Reload systemd units"),
            ShellStep(f"systemctl enable {unit_name}", "Enable service at boot", ignore_error=True),
        ]

    def remove_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        wrapper, unit_path = self._paths(name)
        unit_name = f"sairento-{name}.service"
        return [
            ShellStep(f"systemctl disable --now {unit_name}", "Disable and stop service", ignore_error=True),
            RemoveFileStep(unit_path, "Remove systemd unit"),
            RemoveFileStep(wrapper, "Remove service wrapper"),
            ShellStep("systemctl daemon-reload", "Reload systemd units", ignore_error=True),
        ]

    def verify_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        _, unit_path = self._paths(name)
        unit_name = f"sairento-{name}.service"
        return [
            ShellStep(
                f"test -f '{unit_path}' && systemctl is-enabled {unit_name} >/dev/null 2>&1",
                "Check systemd unit is enabled",
            )
        ]


class SystemdUserTechnique(SairentoTechnique):
    id = "linux-systemd-user"
    name = "Systemd user service"
    platform = "linux"
    privilege = "user"
    difficulty = 2
    summary = "Creates and enables a systemd --user service in ~/.config/systemd/user for the current user."
    params = [
        name_param(),
        payload_param(LINUX_DEMO_PAYLOAD),
        Param("description", "Unit description", default="User helper service", required=False),
    ]

    WRAPPER = "$HOME/.local/share/sairento/{name}.sh"
    UNIT = "$HOME/.config/systemd/user/sairento-{name}.service"

    def _unit(self, name: str, description: str) -> str:
        description = description.replace("\n", " ").strip() or "User helper service"
        return (
            "[Unit]\n"
            f"Description={description}\n"
            "\n"
            "[Service]\n"
            "Type=simple\n"
            'ExecStart="@@HOME@@/.local/share/sairento/' + name + '.sh"\n'
            "Restart=always\n"
            "RestartSec=5\n"
            "\n"
            "[Install]\n"
            "WantedBy=default.target\n"
        )

    def install_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        unit_name = f"sairento-{name}.service"
        wrapper_content = f"#!/usr/bin/env bash\n# Sairento-Step wrapper: {name}\n{params['payload']}\n"
        return [
            FileStep(self.WRAPPER.format(name=name), wrapper_content, "Write user service wrapper", mode=0o755),
            FileStep(self.UNIT.format(name=name), self._unit(name, params.get("description", "")), "Write user systemd unit"),
            ShellStep("systemctl --user daemon-reload", "Reload user systemd units", ignore_error=True),
            ShellStep(f"systemctl --user enable {unit_name}", "Enable user service at login", ignore_error=True),
        ]

    def remove_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        unit_name = f"sairento-{name}.service"
        return [
            ShellStep(f"systemctl --user disable --now {unit_name}", "Disable and stop user service", ignore_error=True),
            RemoveFileStep(self.UNIT.format(name=name), "Remove user systemd unit"),
            RemoveFileStep(self.WRAPPER.format(name=name), "Remove user service wrapper"),
            ShellStep("systemctl --user daemon-reload", "Reload user systemd units", ignore_error=True),
        ]

    def verify_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        unit_name = f"sairento-{name}.service"
        return [
            ShellStep(
                f"test -f \"$HOME/.config/systemd/user/sairento-{name}.service\" && systemctl --user is-enabled {unit_name} >/dev/null 2>&1",
                "Check user service is enabled",
            )
        ]
