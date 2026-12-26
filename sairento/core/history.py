"""JSONL action history stored in the per-user state directory."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List


def history_path(ctx) -> Path:
    return Path(ctx.state_dir) / "history.jsonl"


def append_history(ctx, action: str, technique: str, params: Dict[str, str], result) -> None:
    record = {
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "action": action,
        "technique": technique,
        "name": params.get("name", ""),
        "platform": ctx.platform,
        "success": bool(result.success),
        "message": result.message,
        "steps": [
            {
                "description": step.description,
                "ok": step.ok,
                "output": (step.output or "")[:2000],
            }
            for step in result.results
        ],
    }
    try:
        path = history_path(ctx)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


def read_history(ctx, limit: int = 50) -> List[Dict[str, object]]:
    path = history_path(ctx)
    if not path.exists():
        return []
    entries: List[Dict[str, object]] = []
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except ValueError:
                continue
    except OSError:
        return []
    if limit > 0:
        entries = entries[-limit:]
    return entries
