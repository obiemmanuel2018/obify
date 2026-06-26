from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


SceneRole = Literal["intro", "body", "timeline", "evidence", "transition", "outro"]
BeatKind = Literal["image", "video", "text", "broll", "graphic", "template", "audio"]


@dataclass(frozen=True)
class SceneBeat:
    """A visual or narrative beat inside a scene."""

    beat_id: str
    purpose: str
    description: str
    kind: BeatKind = "image"
    start_sec: float | None = None
    end_sec: float | None = None
    script_segment_id: str | None = None
    asset_ids: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ScenePlan:
    """Scene-level intent before rendering."""

    scene_id: str
    title: str
    narration: str
    role: SceneRole = "body"
    beats: tuple[SceneBeat, ...] = ()
    estimated_duration_sec: float | None = None
    actual_duration_sec: float | None = None
    script_segment_ids: tuple[str, ...] = ()
    desired_template_tags: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
