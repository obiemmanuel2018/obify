from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal


@dataclass(frozen=True)
class ScriptAudioMix:
    role: str
    base_gain_db: float
    duck_under_voiceover: bool = True
    ducked_gain_db: float | None = None
    fade_in_sec: float = 0.0
    fade_out_sec: float = 0.0
    priority: str = "background"


@dataclass(frozen=True)
class ScriptMusicArc:
    id: str
    prompt: str
    start_scene_id: str
    end_scene_id: str
    purpose: str | None = None
    duck_under_voiceover: bool = True
    mix: ScriptAudioMix | None = None


@dataclass(frozen=True)
class ScriptSfxCue:
    id: str
    prompt: str
    start_clip_id: str
    end_clip_id: str | None = None
    prompt_influence: float | None = None
    mix: ScriptAudioMix | None = None


@dataclass(frozen=True)
class ScriptAmbienceCue:
    id: str
    prompt: str
    start_scene_id: str
    end_scene_id: str | None = None
    starts_before_scene_sec: float = 0.0
    ends_after_scene_sec: float = 0.0
    mix: ScriptAudioMix | None = None


@dataclass(frozen=True)
class ScriptVisualClip:
    type: str
    prompt: str
    id: str | None = None
    motion: str | None = None
    duration: str | None = None
    anchor: str | None = None
    ken_burns: str | None = None
    fit: str | None = None
    shot_type: str | None = None
    edit: dict[str, Any] | None = None
    camera: dict[str, Any] | None = None
    grade: dict[str, Any] | None = None
    source_path: str | None = None
    media_candidate_id: str | None = None
    media_source_id: str | None = None
    media_usage: str | None = None
    media_attribution: str | None = None
    ideal_media_type: str | None = None
    selection_reason: str | None = None
    fallback_media_type: str | None = None
    cost_priority: str | None = None


@dataclass(frozen=True)
class ScriptScene:
    id: str
    title: str
    heading: str
    voiceover: str | None = None
    voiceover_tts: str | None = None
    voiceover_direction: str | None = None
    visual: str | None = None
    visual_clips: tuple[ScriptVisualClip, ...] = ()
    visual_ken_burns: str | None = None
    visual_fit: str | None = None
    transition_in: str | None = None
    motion: str | None = None
    audio_intent: str | None = None
    music: str | None = None
    music_mix: ScriptAudioMix | None = None
    sfx: str | None = None
    sfx_mix: ScriptAudioMix | None = None
    sfx_start_clip_id: str | None = None
    sfx_end_clip_id: str | None = None
    characters: tuple[str, ...] = ()
    duration: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    line: int = 0


@dataclass(frozen=True)
class ScriptDocument:
    path: Path | None
    frontmatter: dict[str, Any]
    title: str | None
    scenes: tuple[ScriptScene, ...]
    music_arcs: tuple[ScriptMusicArc, ...] = ()
    sfx_cues: tuple[ScriptSfxCue, ...] = ()
    ambience_cues: tuple[ScriptAmbienceCue, ...] = ()


@dataclass(frozen=True)
class ScriptIssue:
    level: Literal["error", "warning"]
    message: str
    line: int | None = None
