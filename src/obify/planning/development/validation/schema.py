from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from obify.planning.development.models import (
    AudioMix,
    AmbienceCue,
    CharacterDesign,
    DevelopedScene,
    DevelopedScript,
    MusicArc,
    ProductionPriority,
    SfxCue,
    StoryDevelopmentRequest,
    VisualClip,
)


class ProductionPriorityOutput(BaseModel):
    motion: int = Field(default=0, ge=0, le=10)
    video: int = Field(default=0, ge=0, le=10)
    music: int = Field(default=0, ge=0, le=10)
    sfx: int = Field(default=0, ge=0, le=10)
    reason: str | None = None


class AudioMixOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str
    base_gain_db: float
    duck_under_voiceover: bool = True
    ducked_gain_db: float | None = None
    fade_in_sec: float = Field(default=0.0, ge=0)
    fade_out_sec: float = Field(default=0.0, ge=0)
    priority: str = "background"


class VisualClipOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str | None = None
    type: str = "still"
    prompt: str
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


class DevelopedSceneOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    duration: str | None = None
    characters: list[str] = Field(default_factory=list)
    voiceover: str | None = None
    audio_intent: str | None = None
    voiceover_tts: str | None = None
    voiceover_direction: str | None = None
    estimated_voiceover_duration: str | None = None
    voice_profile: str | None = None
    timing_risk: str | None = None
    visual: str | None = None
    visual_clips: list[VisualClipOutput] = Field(default_factory=list)
    visual_ken_burns: str | None = None
    visual_fit: str | None = None
    transition_in: str | None = None
    motion: str | None = None
    music: str | None = None
    music_mix: AudioMixOutput | None = None
    sfx: str | None = None
    sfx_mix: AudioMixOutput | None = None
    sfx_start_clip_id: str | None = None
    sfx_end_clip_id: str | None = None
    production_priority: ProductionPriorityOutput = Field(
        default_factory=ProductionPriorityOutput
    )
    notes: str | None = None


class CharacterDesignOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str | None = None
    description: str | None = None
    prompt: str | None = None
    visual_traits: dict[str, Any] = Field(default_factory=dict)
    lock_strength: str = "high"


class MusicArcOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    prompt: str
    start_scene_id: str
    end_scene_id: str
    purpose: str | None = None
    duck_under_voiceover: bool = True
    mix: AudioMixOutput | None = None


class SfxCueOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    prompt: str
    start_clip_id: str
    end_clip_id: str | None = None
    mix: AudioMixOutput | None = None


class AmbienceCueOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    prompt: str
    start_scene_id: str
    end_scene_id: str | None = None
    starts_before_scene_sec: float = Field(default=0.0, ge=0)
    ends_after_scene_sec: float = Field(default=0.0, ge=0)
    mix: AudioMixOutput | None = None


class DevelopedScriptOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    frontmatter: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)
    development_brief: dict[str, Any] = Field(default_factory=dict)
    creative_treatment: dict[str, Any] = Field(default_factory=dict)
    characters: list[CharacterDesignOutput] = Field(default_factory=list)
    music_arcs: list[MusicArcOutput] = Field(default_factory=list)
    sfx_cues: list[SfxCueOutput] = Field(default_factory=list)
    ambience_cues: list[AmbienceCueOutput] = Field(default_factory=list)
    quality_check: dict[str, Any] = Field(default_factory=dict)
    scenes: list[DevelopedSceneOutput]


def developed_script_output_schema() -> dict[str, Any]:
    return DevelopedScriptOutput.model_json_schema()


def developed_script_from_output(
    output: DevelopedScriptOutput | dict[str, Any],
    *,
    request: StoryDevelopmentRequest,
    provider: str,
    model: str,
) -> DevelopedScript:
    parsed = output if isinstance(output, DevelopedScriptOutput) else DevelopedScriptOutput.model_validate(output)
    title = parsed.title or request.title or request.path.stem.replace("-", " ").title()
    frontmatter = {
        **request.frontmatter,
        **parsed.frontmatter,
        "title": title,
        "source": request.path.name,
        "development_stage": "draft",
        "development_method": "intelligent",
        "development_provider": provider,
        "development_model": model,
        "generated_by": f"{provider}:{model}",
    }
    scenes = tuple(
        DevelopedScene(
            id=scene.id,
            title=scene.title,
            voiceover=scene.voiceover,
            audio_intent=scene.audio_intent,
            voiceover_tts=scene.voiceover_tts,
            voiceover_direction=scene.voiceover_direction,
            estimated_voiceover_duration=scene.estimated_voiceover_duration,
            voice_profile=scene.voice_profile,
            timing_risk=scene.timing_risk,
            visual=scene.visual,
            visual_ken_burns=scene.visual_ken_burns,
            visual_fit=scene.visual_fit,
            transition_in=scene.transition_in,
            visual_clips=tuple(
                VisualClip(
                    type=clip.type,
                    prompt=clip.prompt,
                    id=clip.id,
                    motion=clip.motion,
                    duration=clip.duration,
                    anchor=clip.anchor,
                    ken_burns=clip.ken_burns,
                    fit=clip.fit,
                    shot_type=clip.shot_type,
                    edit=clip.edit,
                    camera=clip.camera,
                    grade=clip.grade,
                    priority=clip.priority,
                    media_preference=clip.media_preference,
                    ideal_media_type=clip.ideal_media_type,
                    selection_reason=clip.selection_reason,
                    fallback_media_type=clip.fallback_media_type,
                    cost_priority=clip.cost_priority,
                    movement_reason=clip.movement_reason,
                    notes=clip.notes,
                    source_path=clip.source_path,
                    media_candidate_id=clip.media_candidate_id,
                    media_source_id=clip.media_source_id,
                    media_usage=clip.media_usage,
                    media_attribution=clip.media_attribution,
                )
                for clip in scene.visual_clips
            ),
            motion=scene.motion,
            music=scene.music,
            music_mix=_mix_from_output(scene.music_mix),
            sfx=scene.sfx,
            sfx_mix=_mix_from_output(scene.sfx_mix),
            sfx_start_clip_id=scene.sfx_start_clip_id,
            sfx_end_clip_id=scene.sfx_end_clip_id,
            characters=tuple(scene.characters),
            duration=scene.duration,
            notes=scene.notes,
            production_priority=ProductionPriority(
                motion=scene.production_priority.motion,
                video=scene.production_priority.video,
                music=scene.production_priority.music,
                sfx=scene.production_priority.sfx,
                reason=scene.production_priority.reason,
            ),
        )
        for scene in parsed.scenes
    )
    return DevelopedScript(
        title=title,
        scenes=scenes,
        frontmatter=frontmatter,
        notes=tuple(parsed.notes)
        or ("Review scene pacing, character locks, music, and SFX before generation.",),
        development_brief=parsed.development_brief,
        creative_treatment=parsed.creative_treatment,
        characters=tuple(
            CharacterDesign(
                id=character.id,
                name=character.name,
                description=character.description,
                prompt=character.prompt,
                visual_traits=character.visual_traits,
                lock_strength=character.lock_strength,
            )
            for character in parsed.characters
        ),
        music_arcs=tuple(
            MusicArc(
                id=arc.id,
                prompt=arc.prompt,
                start_scene_id=arc.start_scene_id,
                end_scene_id=arc.end_scene_id,
                purpose=arc.purpose,
                duck_under_voiceover=arc.duck_under_voiceover,
                mix=_mix_from_output(arc.mix),
            )
            for arc in parsed.music_arcs
        ),
        sfx_cues=tuple(
            SfxCue(
                id=cue.id,
                prompt=cue.prompt,
                start_clip_id=cue.start_clip_id,
                end_clip_id=cue.end_clip_id,
                mix=_mix_from_output(cue.mix),
            )
            for cue in parsed.sfx_cues
        ),
        ambience_cues=tuple(
            AmbienceCue(
                id=cue.id,
                prompt=cue.prompt,
                start_scene_id=cue.start_scene_id,
                end_scene_id=cue.end_scene_id,
                starts_before_scene_sec=cue.starts_before_scene_sec,
                ends_after_scene_sec=cue.ends_after_scene_sec,
                mix=_mix_from_output(cue.mix),
            )
            for cue in parsed.ambience_cues
        ),
        quality_check=parsed.quality_check,
    )


def _mix_from_output(mix: AudioMixOutput | None) -> AudioMix | None:
    if mix is None:
        return None
    return AudioMix(
        role=mix.role,
        base_gain_db=mix.base_gain_db,
        duck_under_voiceover=mix.duck_under_voiceover,
        ducked_gain_db=mix.ducked_gain_db,
        fade_in_sec=mix.fade_in_sec,
        fade_out_sec=mix.fade_out_sec,
        priority=mix.priority,
    )
