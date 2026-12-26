"""Execution engine: parameter resolution, action runner and verification."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple

from .history import append_history
from .models import ActionResult, StepResult, Technique

PRIVILEGE_HINT = {
    "root": "This technique requires root. Re-run with sudo.",
    "admin": "This technique requires Administrator. Re-run from an elevated prompt.",
}


@dataclass
class VerifyResult:
    installed: bool
    technique: str
    message: str = ""
    results: List[StepResult] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.results is None:
            self.results = []


def resolve_params(tech: Technique, raw: Dict[str, str]) -> Tuple[Dict[str, str], List[str]]:
    """Merge user-supplied parameters with defaults, reporting unknown keys."""
    known = {p.key for p in tech.params}
    errors = [f"unknown parameter: {key}" for key in raw if key not in known]
    params = tech.defaults()
    for key, value in raw.items():
        if key in known:
            params[key] = "" if value is None else str(value)
    return params, errors


def _platform_error(tech: Technique, ctx) -> str:
    if tech.platform == ctx.platform:
        return ""
    return (
        f"'{tech.id}' targets {tech.platform}, but this host is {ctx.platform}. "
        f"Use `preview`/`generate` to produce a {tech.platform} script."
    )


def _privilege_error(tech: Technique, ctx) -> str:
    if tech.privilege in ("root", "admin") and not ctx.is_privileged:
        return PRIVILEGE_HINT[tech.privilege]
    return ""


def _run_steps(ctx, steps, stop_on_error: bool = True) -> List[StepResult]:
    results: List[StepResult] = []
    for step in steps:
        try:
            res = step.execute(ctx)
        except Exception as exc:  # keep the UI alive on unexpected errors
            res = StepResult(getattr(step, "description", step.__class__.__name__), False, str(exc))
        results.append(res)
        if not res.ok and stop_on_error:
            break
    return results


def run_action(ctx, tech: Technique, action: str, params: Dict[str, str], raw_errors=None) -> ActionResult:
    """Validate and execute install/remove for a technique."""
    errors = list(raw_errors or [])
    errors.extend(tech.validate(params, action))
    if errors:
        return ActionResult(False, action, tech.id, "Invalid parameters: " + "; ".join(errors))

    err = _platform_error(tech, ctx)
    if err:
        return ActionResult(False, action, tech.id, err)
    err = _privilege_error(tech, ctx)
    if err:
        return ActionResult(False, action, tech.id, err)

    if action == "install":
        steps = tech.install_steps(ctx, params)
    elif action == "remove":
        steps = tech.remove_steps(ctx, params)
    else:
        return ActionResult(False, action, tech.id, f"unsupported action: {action}")

    results = _run_steps(ctx, steps)
    success = all(r.ok for r in results) and bool(results)
    if success:
        message = f"{action} completed ({len(results)} step{'s' if len(results) != 1 else ''})"
    else:
        failed = next((r for r in results if not r.ok), None)
        detail = ""
        if failed is not None:
            detail = f" at step '{failed.description}'"
            if failed.output:
                detail += f": {failed.output.splitlines()[0][:160]}"
        message = f"{action} failed{detail}"

    result = ActionResult(success, action, tech.id, message, results)
    append_history(ctx, action, tech.id, params, result)
    return result


def verify_technique(ctx, tech: Technique, params: Dict[str, str], raw_errors=None) -> VerifyResult:
    """Check whether a technique is currently active on this host."""
    errors = list(raw_errors or [])
    errors.extend(tech.validate(params, "remove"))
    if errors:
        return VerifyResult(False, tech.id, "Invalid parameters: " + "; ".join(errors))
    if tech.platform != ctx.platform:
        return VerifyResult(False, tech.id, _platform_error(tech, ctx))

    steps = tech.verify_steps(ctx, params)
    results = _run_steps(ctx, steps, stop_on_error=False)
    installed = bool(results) and all(r.ok for r in results)
    message = "installed" if installed else "not installed"
    return VerifyResult(installed, tech.id, message, results)
