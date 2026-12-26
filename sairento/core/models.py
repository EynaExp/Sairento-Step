"""Framework data types: parameters, steps, action results and techniques."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,47}$")


@dataclass(frozen=True)
class Param:
    key: str
    label: str
    default: str = ""
    help: str = ""
    required: bool = False
    identity: bool = False


@dataclass
class StepResult:
    description: str
    ok: bool
    output: str = ""
    command: str = ""


@dataclass
class ActionResult:
    success: bool
    action: str
    technique: str
    message: str = ""
    results: List[StepResult] = field(default_factory=list)

    def to_dict(self) -> Dict[str, object]:
        return {
            "success": self.success,
            "action": self.action,
            "technique": self.technique,
            "message": self.message,
            "results": [r.__dict__ for r in self.results],
        }


class Step:
    """A single unit of work that can run live and render to a script."""

    description: str = ""
    ignore_error: bool = False

    def execute(self, ctx) -> StepResult:  # pragma: no cover - abstract
        raise NotImplementedError

    def render_bash(self) -> List[str]:  # pragma: no cover - abstract
        raise NotImplementedError

    def render_cmd(self) -> List[str]:  # pragma: no cover - abstract
        raise NotImplementedError


@dataclass
class ShellStep(Step):
    command: str
    description: str = ""
    ignore_error: bool = False

    def execute(self, ctx) -> StepResult:
        code, output = ctx.run_shell(self.command)
        ok = code == 0 or self.ignore_error
        return StepResult(self.description, ok, output, self.command)

    def render_bash(self) -> List[str]:
        return [self.command]

    def render_cmd(self) -> List[str]:
        return [self.command]


def _heredoc_delim(content: str) -> str:
    delim = "SAIRENTO_EOF"
    while delim in content:
        delim += "_"
    return delim


@dataclass
class FileStep(Step):
    path: str
    content: str
    description: str = ""
    mode: Optional[int] = None
    append: bool = False
    ignore_error: bool = False

    def execute(self, ctx) -> StepResult:
        target = Path(ctx.expand(self.path))
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            text = self.content.replace("@@HOME@@", ctx.home)
            with target.open("a" if self.append else "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
            if self.mode is not None:
                try:
                    target.chmod(self.mode)
                except OSError:
                    pass
            return StepResult(self.description, True, f"wrote {target}", str(target))
        except OSError as exc:
            return StepResult(self.description, self.ignore_error, str(exc), str(target))

    def render_bash(self) -> List[str]:
        from .shell import bash_escape_unquoted_heredoc, sh_path

        path_q = sh_path(self.path)
        lines: List[str] = []
        raw = self.path
        for prefix in ("$HOME/", "~/"):
            if raw.startswith(prefix):
                raw = raw[len(prefix):]
        parent = raw.rsplit("/", 1)[0] if "/" in raw else ""
        if parent:
            if self.path.startswith(("$HOME/", "~/")):
                parent = "$HOME/" + parent
            lines.append("mkdir -p " + sh_path(parent))
        op = ">>" if self.append else ">"
        delim = _heredoc_delim(self.content)
        if "@@HOME@@" in self.content:
            body = "${HOME}".join(
                bash_escape_unquoted_heredoc(part)
                for part in self.content.split("@@HOME@@")
            ).replace("@@HOME@@", "${HOME}")
            lines.append(f"cat {op} {path_q} <<{delim}")
        else:
            body = self.content
            lines.append(f"cat {op} {path_q} <<'{delim}'")
        if body:
            if body.endswith("\n"):
                body = body[:-1]
            lines.extend(body.split("\n"))
        lines.append(delim)
        if self.mode is not None:
            lines.append(f"chmod {self.mode:o} {path_q} >/dev/null 2>&1")
        return lines

    def render_cmd(self) -> List[str]:
        from .shell import ps_encoded_command, ps_quote

        import base64

        payload_b64 = base64.b64encode(self.content.encode("utf-8")).decode("ascii")
        append = "$true" if self.append else "$false"
        ps = "\n".join(
            [
                "$ErrorActionPreference = 'Stop'",
                f"$p = {ps_quote(self.path)}",
                "$p = [Environment]::ExpandEnvironmentVariables($p)",
                "$d = Split-Path -Parent $p",
                "if ($d -and -not (Test-Path -LiteralPath $d)) { New-Item -ItemType Directory -Path $d -Force | Out-Null }",
                f"$b = [Convert]::FromBase64String('{payload_b64}')",
                "$t = [Text.Encoding]::UTF8.GetString($b)",
                "$enc = New-Object Text.UTF8Encoding($false)",
                f"if ({append}) {{ [IO.File]::AppendAllText($p, $t, $enc) }} else {{ [IO.File]::WriteAllText($p, $t, $enc) }}",
            ]
        )
        return [ps_encoded_command(ps)]


@dataclass
class RemoveFileStep(Step):
    path: str
    description: str = ""
    ignore_error: bool = True

    def execute(self, ctx) -> StepResult:
        target = Path(ctx.expand(self.path))
        try:
            if target.exists():
                target.unlink()
                return StepResult(self.description, True, f"removed {target}", str(target))
            return StepResult(self.description, True, f"not present: {target}", str(target))
        except OSError as exc:
            return StepResult(self.description, self.ignore_error, str(exc), str(target))

    def render_bash(self) -> List[str]:
        from .shell import sh_path

        return [f"rm -f -- {sh_path(self.path)}"]

    def render_cmd(self) -> List[str]:
        return [f'if exist "{self.path}" del /f /q "{self.path}" >nul 2>&1']


@dataclass
class RemoveBlockStep(Step):
    path: str
    start_marker: str
    end_marker: str
    description: str = ""
    ignore_error: bool = True

    def execute(self, ctx) -> StepResult:
        target = Path(ctx.expand(self.path))
        if not target.exists():
            return StepResult(self.description, True, f"not present: {target}", str(target))
        try:
            lines = target.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
            kept: List[str] = []
            inside = False
            changed = False
            for line in lines:
                if not inside and self.start_marker in line:
                    inside = True
                    changed = True
                    continue
                if inside:
                    if self.end_marker in line:
                        inside = False
                    continue
                kept.append(line)
            if changed:
                target.write_text("".join(kept), encoding="utf-8", newline="")
            return StepResult(self.description, True, f"cleaned {target}" if changed else "nothing to clean", str(target))
        except OSError as exc:
            return StepResult(self.description, self.ignore_error, str(exc), str(target))

    def render_bash(self) -> List[str]:
        from .shell import sed_pattern, sh_path

        p = sh_path(self.path)
        start = sed_pattern(self.start_marker)
        end = sed_pattern(self.end_marker)
        return [f"if [ -f {p} ]; then sed -i '/{start}/,/{end}/d' {p}; fi"]

    def render_cmd(self) -> List[str]:
        raise NotImplementedError("RemoveBlockStep is POSIX-only")


DIFFICULTY_LABELS = {1: "easy", 2: "medium", 3: "hard", 4: "expert"}


class Technique:
    """Base class for every persistence technique."""

    id: str = ""
    name: str = ""
    platform: str = "linux"  # linux | windows
    privilege: str = "user"  # user | root | admin
    difficulty: int = 2  # 1 easy | 2 medium | 3 hard | 4 expert
    summary: str = ""
    params: List[Param] = []

    @property
    def difficulty_label(self) -> str:
        return DIFFICULTY_LABELS.get(self.difficulty, "medium")

    def defaults(self) -> Dict[str, str]:
        return {p.key: p.default for p in self.params}

    def validate(self, params: Dict[str, str], action: str) -> List[str]:
        errors: List[str] = []
        for p in self.params:
            value = params.get(p.key, "") or ""
            required = p.required if action == "install" else p.identity
            if required and not value.strip():
                errors.append(f"missing required parameter: {p.key} ({p.label})")
        name = (params.get("name") or "").strip()
        if name and not NAME_RE.match(name):
            errors.append(
                "parameter 'name' must start with a letter or digit and contain only "
                "letters, digits, '.', '_' or '-' (max 48 chars)"
            )
        if action == "install":
            payload = params.get("payload") or ""
            if payload and "\x00" in payload:
                errors.append("parameter 'payload' must not contain NUL bytes")
        return errors

    def install_steps(self, ctx, params: Dict[str, str]) -> List[Step]:
        raise NotImplementedError

    def remove_steps(self, ctx, params: Dict[str, str]) -> List[Step]:
        raise NotImplementedError

    def verify_steps(self, ctx, params: Dict[str, str]) -> List[Step]:
        raise NotImplementedError

    def prepare_artifacts(self, ctx, params: Dict[str, str], out_dir: str):
        """Optional hook: create companion files for generated scripts.

        Returns (files, errors) where files is a list of (label, path).
        """
        return [], []
