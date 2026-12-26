"""Linux XDG autostart (.desktop) technique."""

from __future__ import annotations

from typing import Dict, List

from ..base import LINUX_DEMO_PAYLOAD, SairentoTechnique, name_param, payload_param
from ...core.models import FileStep, RemoveFileStep, ShellStep, Step


class XdgAutostartTechnique(SairentoTechnique):
    id = "linux-xdg-autostart"
    name = "XDG autostart (.desktop)"
    platform = "linux"
    privilege = "user"
    difficulty = 1
    summary = "Installs a .desktop autostart entry in ~/.config/autostart that launches a wrapper on desktop login."
    params = [
        name_param(),
        payload_param(LINUX_DEMO_PAYLOAD),
    ]

    WRAPPER = "$HOME/.local/share/sairento/{name}.sh"
    DESKTOP = "$HOME/.config/autostart/sairento-{name}.desktop"

    def _desktop(self, name: str) -> str:
        return (
            "[Desktop Entry]\n"
            "Type=Application\n"
            f"Name=Sairento {name}\n"
            f'Exec="@@HOME@@/.local/share/sairento/{name}.sh"\n'
            "Terminal=false\n"
            "X-GNOME-Autostart-enabled=true\n"
        )

    def install_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        wrapper_content = f"#!/usr/bin/env bash\n# Sairento-Step wrapper: {name}\n{params['payload']}\n"
        return [
            FileStep(self.WRAPPER.format(name=name), wrapper_content, "Write autostart wrapper", mode=0o755),
            FileStep(self.DESKTOP.format(name=name), self._desktop(name), "Write XDG autostart entry"),
        ]

    def remove_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        return [
            RemoveFileStep(self.DESKTOP.format(name=name), "Remove XDG autostart entry"),
            RemoveFileStep(self.WRAPPER.format(name=name), "Remove autostart wrapper"),
        ]

    def verify_steps(self, ctx, params) -> List[Step]:
        name = params["name"].strip()
        return [
            ShellStep(f'test -f "$HOME/.config/autostart/sairento-{name}.desktop"', "Check autostart entry exists")
        ]
