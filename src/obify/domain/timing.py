from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


TimingSource = Literal["estimate", "voiceover", "manual", "imported"]


@dataclass(frozen=True)
class TimingCue:
    """Concrete timing derived from generated media, usually voiceover."""

    cue_id: str
    scene_id: str
    start_sec: float
    end_sec: float
    source: TimingSource = "voiceover"
    script_segment_id: str | None = None
    beat_id: str | None = None
    text: str | None = None
    confidence: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def duration_sec(self) -> float:
        return max(0.0, self.end_sec - self.start_sec)


@dataclass(frozen=True)
class VoiceoverPlan:
    """Generated narration audio used to derive the real timeline."""

    asset_id: str
    path: str
    duration_sec: float
    provider: str | None = None
    voice_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TimingPlan:
    """Real timeline used by visuals, sound, templates, and renderers."""

    duration_sec: float
    cues: tuple[TimingCue, ...] = ()
    source: TimingSource = "voiceover"
    voiceover: VoiceoverPlan | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
