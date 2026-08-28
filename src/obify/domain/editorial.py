from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def minimum_editorial_beats(target_duration_sec: float | None) -> int:
    """Return the workflow minimum for an editorial structure at this duration.

    This is a production boundary, not a creative preference.  Role overrides can
    shape a story's movement, but cannot lower this structural floor.
    """

    target_duration = float(target_duration_sec or 0.0)
    if target_duration <= 0:
        return 2
    return max(3, min(10, round(target_duration / 75)))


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
