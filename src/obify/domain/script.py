from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


ScriptSegmentKind = Literal["narration", "dialogue", "title", "caption", "lower_third"]


@dataclass(frozen=True)
class ScriptSegment:
    """A spoken script segment that can later be timed against voiceover."""

    segment_id: str
    scene_id: str
    text: str
    kind: ScriptSegmentKind = "narration"
    estimated_duration_sec: float | None = None
    speaker: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ScriptPlan:
    """The narration plan for an episode."""

    title: str
    segments: tuple[ScriptSegment, ...] = ()
    synopsis: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
