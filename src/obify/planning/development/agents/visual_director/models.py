from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class VisualAssignment:
    scene_id: str
    clips: tuple[dict, ...]
    transition_in: str | None = None

