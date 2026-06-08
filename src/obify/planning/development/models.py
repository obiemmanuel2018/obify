from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ContentDevelopmentRequest:
    path: Path
    frontmatter: dict[str, Any]
    title: str | None
    body: str
    target_duration: str | None = None
    tone: str | None = None
    visual_style: str | None = None
    audience: str | None = None
    constraints: tuple[str, ...] = ()
    channel_name: str | None = None
    channel_opening: dict[str, Any] = field(default_factory=dict)
    content_mode: str = "documentary"
    format_profile: str = "long_form_narrative"
    character_policy: str | None = None
    topic: str | None = None
    research_brief: str | None = None
    production_notes: str | None = None
    source_material: str | None = None
    reporting_cutoff: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    research_dossier: dict[str, Any] | None = None
    media_approvals: dict[str, Any] | None = None


# Compatibility alias for existing documentary-first callers.
StoryDevelopmentRequest = ContentDevelopmentRequest


@dataclass(frozen=True)
class ProductionPriority:
    motion: int = 0
    video: int = 0
    music: int = 0
    sfx: int = 0
    reason: str | None = None


@dataclass(frozen=True)
class AudioMix:
    role: str
    base_gain_db: float
    duck_under_voiceover: bool = True
    ducked_gain_db: float | None = None
    fade_in_sec: float = 0.0
    fade_out_sec: float = 0.0
    priority: str = "background"


@dataclass(frozen=True)
class MusicArc:
    id: str
    prompt: str
    start_scene_id: str
    end_scene_id: str
    purpose: str | None = None
    duck_under_voiceover: bool = True
    mix: AudioMix | None = None


@dataclass(frozen=True)
class SfxCue:
    id: str
    prompt: str
    start_clip_id: str
    end_clip_id: str | None = None
    mix: AudioMix | None = None


@dataclass(frozen=True)
class AmbienceCue:
    id: str
    prompt: str
    start_scene_id: str
    end_scene_id: str | None = None
    starts_before_scene_sec: float = 0.0
    ends_after_scene_sec: float = 0.0
    mix: AudioMix | None = None


@dataclass(frozen=True)
class VisualClip:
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
    priority: str | None = None
    media_preference: str | None = None
    ideal_media_type: str | None = None
    selection_reason: str | None = None
    fallback_media_type: str | None = None
    cost_priority: str | None = None
    movement_reason: str | None = None
    notes: str | None = None
    source_path: str | None = None
    media_candidate_id: str | None = None
    media_source_id: str | None = None
    media_usage: str | None = None
    media_attribution: str | None = None


@dataclass(frozen=True)
class DevelopedScene:
    id: str
    title: str
    voiceover: str | None
    visual: str | None = None
    visual_clips: tuple[VisualClip, ...] = ()
    visual_ken_burns: str | None = None
    visual_fit: str | None = None
    transition_in: str | None = None
    audio_intent: str | None = None
    voiceover_tts: str | None = None
    voiceover_direction: str | None = None
    estimated_voiceover_duration: str | None = None
    voice_profile: str | None = None
    timing_risk: str | None = None
    motion: str | None = None
    music: str | None = None
    music_mix: AudioMix | None = None
    sfx: str | None = None
    sfx_mix: AudioMix | None = None
    sfx_start_clip_id: str | None = None
    sfx_end_clip_id: str | None = None
    characters: tuple[str, ...] = ()
    duration: str | None = None
    notes: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    production_priority: ProductionPriority = field(default_factory=ProductionPriority)


@dataclass(frozen=True)
class CharacterDesign:
    id: str
    name: str | None = None
    description: str | None = None
    prompt: str | None = None
    visual_traits: dict[str, Any] = field(default_factory=dict)
    lock_strength: str = "high"


@dataclass(frozen=True)
class DevelopedScript:
    title: str
    scenes: tuple[DevelopedScene, ...]
    frontmatter: dict[str, Any] = field(default_factory=dict)
    notes: tuple[str, ...] = ()
    development_brief: dict[str, Any] = field(default_factory=dict)
    creative_treatment: dict[str, Any] = field(default_factory=dict)
    characters: tuple[CharacterDesign, ...] = ()
    music_arcs: tuple[MusicArc, ...] = ()
    sfx_cues: tuple[SfxCue, ...] = ()
    ambience_cues: tuple[AmbienceCue, ...] = ()
    quality_check: dict[str, Any] = field(default_factory=dict)
