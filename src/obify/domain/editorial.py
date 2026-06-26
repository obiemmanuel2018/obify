from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class EditorialBeat:
    """Editorial beat before it becomes script and scene direction."""

    beat_id: str
    summary: str
    purpose: str = "body"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class EditorialPlan:
    """Editorial structure for an episode before script writing."""

    title: str
    premise: str
    beats: tuple[EditorialBeat, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
