"""Standalone deploy/remove script generation from technique steps."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Tuple

from .. import __version__
from .shell import shq


def _timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _bash_step_lines(step) -> List[str]:
    out: List[str] = []
    if step.description:
        out.append("printf '%s\\n' " + shq("[*] " + step.description))
    rendered = step.render_bash()
    if step.ignore_error and rendered:
        rendered[-1] = rendered[-1] + " || true"
    out.extend(rendered)
    return out


def _cmd_step_lines(step) -> List[str]:
    out: List[str] = []
    if step.description:
        out.append(f"echo [*] {step.description}")
    rendered = step.render_cmd()
    out.extend(rendered)
    if not step.ignore_error:
        out.append("if errorlevel 1 (echo [!] Step failed. & exit /b 1)")
    return out


def _build_header_bash(tech, action: str, params: Dict[str, str]) -> List[str]:
    lines = [
        "#!/usr/bin/env bash",
        f"# Sairento-Step v{__version__} - generated persistence script",
        f"# Technique : {tech.name} ({tech.id})",
        f"# Action    : {action}",
        f"# Platform  : {tech.platform}",
        f"# Privilege : {tech.privilege}",
        f"# Instance  : {params.get('name', '')}",
        f"# Generated : {_timestamp()}",
        "# Review before running. For authorised security testing only.",
        "set -euo pipefail",
        "",
    ]
    if tech.privilege == "root":
        lines.extend(
            [
                'if [ "${EUID:-$(id -u)}" -ne 0 ]; then',
                "  printf '%s\\n' '[!] This technique requires root. Re-run with sudo.' >&2",
                "  exit 1",
                "fi",
                "",
            ]
        )
    return lines


def _build_header_cmd(tech, action: str, params: Dict[str, str]) -> List[str]:
    lines = [
        "@echo off",
        "chcp 65001 >nul",
        "setlocal",
        f":: Sairento-Step v{__version__} - generated persistence script",
        f":: Technique : {tech.name} ({tech.id})",
        f":: Action    : {action}",
        f":: Platform  : {tech.platform}",
        f":: Privilege : {tech.privilege}",
        f":: Instance  : {params.get('name', '')}",
        f":: Generated : {_timestamp()}",
        ":: Review before running. For authorised security testing only.",
        "",
    ]
    if tech.privilege == "admin":
        lines.extend(
            [
                "net session >nul 2>&1",
                "if errorlevel 1 (",
                "  echo [!] This technique requires Administrator privileges. >&2",
                "  exit /b 1",
                ")",
                "",
            ]
        )
    return lines


def render_script(tech, action: str, params: Dict[str, str]) -> str:
    """Render a complete standalone script (str, LF for bash / CRLF for bat)."""
    if action == "install":
        steps = tech.install_steps(None, params)  # type: ignore[arg-type]
    elif action == "remove":
        steps = tech.remove_steps(None, params)  # type: ignore[arg-type]
    else:
        raise ValueError(f"unsupported action: {action}")

    if tech.platform == "windows":
        lines = _build_header_cmd(tech, action, params)
        for step in steps:
            lines.extend(_cmd_step_lines(step))
        lines.extend(["", "echo.", "echo [+] Done.", "endlocal", "exit /b 0", ""])
        return "\r\n".join(lines)

    lines = _build_header_bash(tech, action, params)
    for step in steps:
        lines.extend(_bash_step_lines(step))
    lines.extend(["", "printf '%s\\n' '[+] Done.'", ""])
    return "\n".join(lines)


def preview_script(tech, action: str, params: Dict[str, str]) -> str:
    return render_script(tech, action, params)


def _bash_command_lines(step) -> List[str]:
    out: List[str] = []
    if step.description:
        out.append("# [*] " + step.description)
    rendered = step.render_bash()
    if step.ignore_error and rendered:
        rendered[-1] = rendered[-1] + " || true"
    out.extend(rendered)
    return out


def _cmd_command_lines(step) -> List[str]:
    out: List[str] = []
    if step.description:
        out.append(":: [*] " + step.description)
    out.extend(step.render_cmd())
    return out


def render_commands(tech, action: str, params: Dict[str, str]) -> str:
    """Render just the commands for manual copy-paste (no shebang/guards/exit)."""
    if action == "install":
        steps = tech.install_steps(None, params)  # type: ignore[arg-type]
    elif action == "remove":
        steps = tech.remove_steps(None, params)  # type: ignore[arg-type]
    else:
        raise ValueError(f"unsupported action: {action}")

    if tech.platform == "windows":
        lines = [
            f":: Sairento-Step v{__version__} - {tech.name} ({tech.id}) [{action}]",
            f":: Platform: windows | Privilege: {tech.privilege}",
            ":: Review before running. For authorised security testing only.",
        ]
        if tech.privilege == "admin":
            lines.append(":: Requires Administrator: run from an elevated cmd prompt.")
        lines.append("")
        for step in steps:
            lines.extend(_cmd_command_lines(step))
        return "\r\n".join(lines) + "\r\n"

    lines = [
        f"# Sairento-Step v{__version__} - {tech.name} ({tech.id}) [{action}]",
        f"# Platform: linux | Privilege: {tech.privilege}",
        "# Review before running. For authorised security testing only.",
    ]
    if tech.privilege == "root":
        lines.append("# Requires root: run these commands from a root shell (sudo -i).")
    lines.append("")
    for step in steps:
        lines.extend(_bash_command_lines(step))
    return "\n".join(lines) + "\n"


def script_filename(tech, action: str, params: Dict[str, str]) -> str:
    ext = "bat" if tech.platform == "windows" else "sh"
    name = params.get("name", "sairento")
    return f"{tech.id}_{name}_{action}.{ext}"


def write_scripts(
    tech,
    params: Dict[str, str],
    action: str = "both",
    out_dir: str = "generated",
    ctx=None,
) -> Tuple[List[Tuple[str, str]], List[str], List[Tuple[str, str]]]:
    """Write generated scripts (and any companion artifacts) to out_dir.

    Returns (list of (action, path), error messages, list of (label, path)
    companion artifacts). Companion artifacts are produced by
    technique.prepare_artifacts() when an install script is requested.
    """
    actions = ["install", "remove"] if action == "both" else [action]
    written: List[Tuple[str, str]] = []
    errors: List[str] = []
    artifacts: List[Tuple[str, str]] = []
    target_dir = Path(out_dir)

    artifact_errors: List[str] = []
    if "install" in actions and not tech.validate(params, "install"):
        if ctx is None:
            from .context import Context

            ctx = Context.detect()
        try:
            artifacts, artifact_errors = tech.prepare_artifacts(ctx, params, str(target_dir))
        except Exception as exc:  # noqa: BLE001 - report build/prepare failure
            artifact_errors = [str(exc)]
        errors.extend(f"install: {msg}" for msg in artifact_errors)

    for act in actions:
        validation_errors = tech.validate(params, act)
        if validation_errors:
            errors.extend(f"{act}: {msg}" for msg in validation_errors)
            continue
        if act == "install" and artifact_errors:
            # Do not emit an installer whose companion DLL/MUI is missing.
            continue
        script = render_script(tech, act, params)
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            path = target_dir / script_filename(tech, act, params)
            path.write_bytes(script.encode("utf-8"))
            try:
                path.chmod(0o755)
            except OSError:
                pass
            written.append((act, str(path)))
        except OSError as exc:
            errors.append(f"{act}: {exc}")
    return written, errors, artifacts
