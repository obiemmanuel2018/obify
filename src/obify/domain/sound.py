"""Typed editorial sound-planning contracts."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


SoundCueKind = Literal["music", "ambience", "sfx", "silence"]
SoundPlaybackMode = Literal["under_voiceover", "music_only", "sfx_only", "silence"]


@dataclass(frozen=True)
class SoundDirectionCue:
    """A creative sound decision anchored to authored narration boundaries."""

    cue_id: str
    kind: SoundCueKind
    playback_mode: SoundPlaybackMode
    story_purpose: str
    mood: str | None = None
    prompt: str | None = None
    start_after_segment_id: str | None = None
    end_after_segment_id: str | None = None
    pause_after_segment_id: str | None = None
    pause_duration_sec: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SoundDirectionPlan:
    """Pre-synthesis editorial intent used to reserve narration gaps."""

    cues: tuple[SoundDirectionCue, ...] = ()
    source: str = "sound_direction"
    diagnostics: tuple[dict[str, Any], ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SoundCue:
    """A resolved audio interval on the real voiceover timeline."""

    cue_id: str
    kind: SoundCueKind
    playback_mode: SoundPlaybackMode
    start_sec: float
    end_sec: float
    story_purpose: str
    mood: str | None = None
    prompt: str | None = None
    generation_status: str = "planned"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SoundTimeline:
    """Validated, resolved sound edit for an episode."""

    duration_sec: float
    cues: tuple[SoundCue, ...] = ()
    source: str = "sound_timeline_v1"
    diagnostics: tuple[dict[str, Any], ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
