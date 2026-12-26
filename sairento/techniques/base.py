"""Shared helpers for built-in techniques."""

from __future__ import annotations

from typing import List

from ..core.models import Param, Technique

LINUX_DEMO_PAYLOAD = 'echo "[sairento] payload executed" >> /tmp/sairento-proof.log'
WINDOWS_DEMO_PAYLOAD = 'cmd /c echo [sairento] payload executed >> "%TEMP%\\sairento-proof.txt"'


def name_param() -> Param:
    return Param(
        key="name",
        label="Instance name",
        default="sairento",
        help="Identifier used in file and marker names (letters, digits, . _ -)",
        required=True,
        identity=True,
    )


def payload_param(default: str) -> Param:
    return Param(
        key="payload",
        label="Payload command",
        default=default,
        help="Command that runs when persistence triggers",
        required=True,
    )


def require_regex(params, key: str, pattern, message: str, errors: List[str]) -> None:
    import re

    value = params.get(key, "") or ""
    if value and not re.match(pattern, value):
        errors.append(message)


def no_quotes_newlines(params, keys) -> List[str]:
    """Validate path-like parameters that are interpolated into cmd quoting."""
    errors: List[str] = []
    for key in keys:
        value = params.get(key, "") or ""
        if any(ch in value for ch in ('"', "\n", "\r", "\x00")):
            errors.append(
                f"parameter '{key}' must be a single path/value without double quotes, newlines or NUL bytes"
            )
    return errors


def yes_no_errors(params, keys) -> List[str]:
    errors: List[str] = []
    for key in keys:
        value = (params.get(key) or "").strip().lower()
        if value not in ("yes", "no"):
            errors.append(f"parameter '{key}' must be 'yes' or 'no'")
    return errors


class SairentoTechnique(Technique):
    """Technique with simple extra validation hook."""

    def validate(self, params, action: str) -> List[str]:
        errors = super().validate(params, action)
        errors.extend(self.extra_validate(params, action))
        return errors

    def extra_validate(self, params, action: str) -> List[str]:
        return []
