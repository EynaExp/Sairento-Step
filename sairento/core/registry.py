"""Technique registry."""

from __future__ import annotations

from typing import Dict, List, Optional

from .models import Technique


def get_techniques() -> List[Technique]:
    """Return all built-in techniques in a stable, readable order."""
    from ..techniques import all_techniques

    techs = list(all_techniques())
    techs.sort(key=lambda t: (getattr(t, "difficulty", 2), t.id))
    seen: Dict[str, Technique] = {}
    for tech in techs:
        if not tech.id:
            raise ValueError(f"technique {tech.__class__.__name__} has no id")
        if tech.id in seen:
            raise ValueError(f"duplicate technique id: {tech.id}")
        seen[tech.id] = tech
    return techs


def get_technique(technique_id: str) -> Optional[Technique]:
    for tech in get_techniques():
        if tech.id == technique_id:
            return tech
    return None
