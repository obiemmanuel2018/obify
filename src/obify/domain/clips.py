from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


ClipKind = Literal["image", "video", "broll", "graphic"]


@dataclass(frozen=True)
class VoiceoverAlignmentSegment:
    """A timed voiceover span that can anchor scenes and clips."""

    segment_id: str
    start_sec: float
    end_sec: float
    text: str
    scene_id: str | None = None
    script_segment_id: str | None = None
    confidence: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def duration_sec(self) -> float:
        return max(0.0, self.end_sec - self.start_sec)


@dataclass(frozen=True)
class VoiceoverAlignment:
    """Sentence or phrase timing derived from generated narration."""

    voiceover_asset_id: str
    duration_sec: float
    segments: tuple[VoiceoverAlignmentSegment, ...] = ()
    source: str = "voiceover"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Clip:
    """A timed visual unit matched to a narration span."""

    clip_id: str
    scene_id: str
    start_sec: float
    end_sec: float
    kind: ClipKind = "image"
    narration: str | None = None
    visual_brief: str | None = None
    viewer_takeaway: str | None = None
    visual_purpose: str | None = None
    character_ids: tuple[str, ...] = ()
    motion_style: str | None = None
    asset_request_ids: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def duration_sec(self) -> float:
        return max(0.0, self.end_sec - self.start_sec)


@dataclass(frozen=True)
class ClipPlan:
    """Timed clip plan for the full episode."""

    clips: tuple[Clip, ...] = ()
    source: str = "voiceover_alignment"
    metadata: dict[str, Any] = field(default_factory=dict)
