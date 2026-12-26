"""Command line interface for Sairento-Step."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Dict, List, Optional

from . import __version__
from .core import Context, preview_script, resolve_params, run_action, verify_technique, write_scripts
from .core.history import read_history
from .core.registry import get_technique, get_techniques

BOLD = "\x1b[1m"
DIM = "\x1b[2m"
RED = "\x1b[31m"
GREEN = "\x1b[32m"
YELLOW = "\x1b[33m"
CYAN = "\x1b[36m"
RESET = "\x1b[0m"


def _color(enabled: bool, code: str, text: str) -> str:
    return f"{code}{text}{RESET}" if enabled else text


def _print_result(result, color: bool) -> None:
    status = _color(color, GREEN, "OK") if result.success else _color(color, RED, "FAILED")
    print(f"[{status}] {result.action} {result.technique}: {result.message}")
    for step in result.results:
        mark = _color(color, GREEN, "[ok]") if step.ok else _color(color, RED, "[!!]")
        print(f"  {mark} {step.description}")
        if step.output:
            for line in step.output.splitlines():
                print(f"       {line}")


def parse_params(items: Optional[List[str]]) -> Dict[str, str]:
    params: Dict[str, str] = {}
    for item in items or []:
        if "=" not in item:
            raise ValueError(f"parameter must be KEY=VALUE, got: {item}")
        key, value = item.split("=", 1)
        key = key.strip()
        if not key:
            raise ValueError(f"empty parameter key in: {item}")
        params[key] = value
    return params


def _require_technique(technique_id: str):
    tech = get_technique(technique_id)
    if tech is None:
        ids = ", ".join(t.id for t in get_techniques())
        print(f"error: unknown technique '{technique_id}'\navailable: {ids}", file=sys.stderr)
    return tech


def cmd_list(args) -> int:
    color = sys.stdout.isatty()
    techs = get_techniques()
    if args.platform != "all":
        techs = [t for t in techs if t.platform == args.platform]
    if args.json:
        print(json.dumps([{
            "id": t.id, "name": t.name, "platform": t.platform,
            "privilege": t.privilege, "difficulty": t.difficulty,
            "difficulty_label": t.difficulty_label, "summary": t.summary,
        } for t in techs], indent=2))
        return 0
    if not techs:
        print("no techniques match the filter")
        return 0
    print(_color(color, BOLD, f"Sairento-Step v{__version__} - {len(techs)} techniques"))
    print()
    header = f"{'ID':<26} {'OS':<8} {'PRIV':<5} {'DIFF':<7} {'NAME'}"
    print(_color(color, BOLD, header))
    print("-" * min(len(header) + 30, 100))
    for t in techs:
        print(f"{t.id:<26} {t.platform:<8} {t.privilege:<5} {t.difficulty_label:<7} {t.name}")
    return 0


def cmd_show(args) -> int:
    tech = _require_technique(args.id)
    if tech is None:
        return 2
    print(f"{tech.name} ({tech.id})")
    print(f"  Platform  : {tech.platform}")
    print(f"  Privilege : {tech.privilege}")
    print(f"  Difficulty: {tech.difficulty_label}")
    print(f"  Summary   : {tech.summary}")
    print("  Parameters:")
    for p in tech.params:
        flags = []
        if p.required:
            flags.append("required")
        if p.identity:
            flags.append("identifies instance")
        flag_text = f" [{', '.join(flags)}]" if flags else ""
        print(f"    {p.key:<12} default={p.default!r}{flag_text}")
        if p.help:
            print(f"                 {p.help}")
    return 0


def cmd_preview(args) -> int:
    tech = _require_technique(args.id)
    if tech is None:
        return 2
    try:
        raw = parse_params(args.param)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    params, raw_errors = resolve_params(tech, raw)
    errors = raw_errors + tech.validate(params, args.action)
    if errors:
        for err in errors:
            print(f"error: {err}", file=sys.stderr)
        return 2
    sys.stdout.write(preview_script(tech, args.action, params))
    return 0


def cmd_generate(args) -> int:
    tech = _require_technique(args.id)
    if tech is None:
        return 2
    try:
        raw = parse_params(args.param)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    params, raw_errors = resolve_params(tech, raw)
    for err in raw_errors:
        print(f"error: {err}", file=sys.stderr)
    if raw_errors:
        return 2
    written, errors, artifacts = write_scripts(tech, params, args.action, args.out, Context.detect())
    for label, path in artifacts:
        print(f"generated {label}: {path}")
    for act, path in written:
        print(f"generated {act}: {path}")
    for err in errors:
        print(f"error: {err}", file=sys.stderr)
    return 0 if not errors and written else 2


def _run_live(args, action: str) -> int:
    tech = _require_technique(args.id)
    if tech is None:
        return 2
    try:
        raw = parse_params(args.param)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    ctx = Context.detect()
    params, raw_errors = resolve_params(tech, raw)
    result = run_action(ctx, tech, action, params, raw_errors)
    if getattr(args, "json", False):
        print(json.dumps(result.to_dict(), indent=2))
    else:
        _print_result(result, sys.stdout.isatty())
    return 0 if result.success else 1


def cmd_status(args) -> int:
    color = sys.stdout.isatty()
    ctx = Context.detect()
    if not args.id:
        techs = [t for t in get_techniques() if t.platform == ctx.platform]
        print(f"{'ID':<26} {'PRIV':<5} {'STATUS':<12} NAME")
        for tech in techs:
            params, raw_errors = resolve_params(tech, {})
            vr = verify_technique(ctx, tech, params, raw_errors)
            label = "installed" if vr.installed else "not installed"
            label = _color(color, GREEN if vr.installed else DIM, label)
            print(f"{tech.id:<26} {tech.privilege:<5} {label:<12} {tech.name}")
        return 0
    tech = _require_technique(args.id)
    if tech is None:
        return 2
    try:
        raw = parse_params(args.param)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    params, raw_errors = resolve_params(tech, raw)
    vr = verify_technique(ctx, tech, params, raw_errors)
    if args.json:
        print(json.dumps({
            "technique": vr.technique, "installed": vr.installed,
            "message": vr.message,
            "results": [r.__dict__ for r in vr.results],
        }, indent=2))
    else:
        label = _color(color, GREEN, "INSTALLED") if vr.installed else _color(color, YELLOW, "NOT INSTALLED")
        print(f"{tech.id}: {label} - {vr.message}")
        for step in vr.results:
            if not step.ok and step.output:
                print(f"  {step.description}: {step.output.splitlines()[0]}")
    return 0 if vr.installed else 1


def cmd_logs(args) -> int:
    ctx = Context.detect()
    entries = read_history(ctx, args.limit)
    if args.json:
        print(json.dumps(entries, indent=2))
        return 0
    if not entries:
        print("no history recorded yet")
        return 0
    for entry in entries:
        status = "OK" if entry.get("success") else "FAIL"
        print(
            f"{entry.get('ts', '?'):<22} {status:<4} {str(entry.get('action', '')):<8} "
            f"{str(entry.get('technique', '')):<24} name={entry.get('name', '')!r}  {entry.get('message', '')}"
        )
    return 0


def cmd_tui(args) -> int:
    from .ui.tui import run_tui

    ctx = Context.detect()
    return run_tui(ctx)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sairento",
        description="Sairento-Step - cross-platform persistence framework (authorised testing only)",
    )
    parser.add_argument("--version", action="version", version=f"Sairento-Step {__version__}")
    sub = parser.add_subparsers(dest="command")

    p_tui = sub.add_parser("tui", help="Launch the interactive terminal UI")
    p_tui.set_defaults(func=cmd_tui)

    p_list = sub.add_parser("list", help="List persistence techniques")
    p_list.add_argument("--platform", choices=["all", "linux", "windows"], default="all")
    p_list.add_argument("--json", action="store_true")
    p_list.set_defaults(func=cmd_list)

    p_show = sub.add_parser("show", help="Show details and parameters for a technique")
    p_show.add_argument("id")
    p_show.set_defaults(func=cmd_show)

    def add_param_option(p):
        p.add_argument("-p", "--param", action="append", default=[], metavar="KEY=VALUE",
                       help="Technique parameter (repeatable)")

    p_prev = sub.add_parser("preview", help="Print a generated install/remove script to stdout")
    p_prev.add_argument("id")
    p_prev.add_argument("--action", choices=["install", "remove"], default="install")
    add_param_option(p_prev)
    p_prev.set_defaults(func=cmd_preview)

    p_gen = sub.add_parser("generate", help="Write standalone install/remove scripts to disk")
    p_gen.add_argument("id")
    p_gen.add_argument("--action", choices=["install", "remove", "both"], default="both")
    p_gen.add_argument("-o", "--out", default="generated", help="Output directory (default: generated)")
    add_param_option(p_gen)
    p_gen.set_defaults(func=cmd_generate)

    p_inst = sub.add_parser("install", help="Install a technique on this host")
    p_inst.add_argument("id")
    add_param_option(p_inst)
    p_inst.add_argument("--json", action="store_true")
    p_inst.set_defaults(func=lambda a: _run_live(a, "install"))

    p_rem = sub.add_parser("remove", help="Remove a technique from this host")
    p_rem.add_argument("id")
    add_param_option(p_rem)
    p_rem.add_argument("--json", action="store_true")
    p_rem.set_defaults(func=lambda a: _run_live(a, "remove"))

    p_stat = sub.add_parser("status", help="Check whether techniques are installed")
    p_stat.add_argument("id", nargs="?")
    add_param_option(p_stat)
    p_stat.add_argument("--json", action="store_true")
    p_stat.set_defaults(func=cmd_status)

    p_logs = sub.add_parser("logs", help="Show recorded action history")
    p_logs.add_argument("-n", "--limit", type=int, default=20)
    p_logs.add_argument("--json", action="store_true")
    p_logs.set_defaults(func=cmd_logs)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    if not argv:
        if sys.stdin.isatty() and sys.stdout.isatty():
            argv = ["tui"]
        else:
            argv = ["list"]
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130
