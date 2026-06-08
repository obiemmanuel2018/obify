import re
from pathlib import Path
from typing import Annotated, Any, Literal, Union

import yaml
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

from obify.core.models import CameraMove, KenBurns


_RESOLUTION_RE = re.compile(r"^\d{3,5}x\d{3,5}$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class EditSpec(_Strict):
    emphasis: Literal["low", "medium", "high"] = "medium"
    hold_after_sec: float = Field(default=0.0, ge=0)
    silence_after_sec: float = Field(default=0.0, ge=0)
    cut_style: Literal["normal", "hard", "soft", "delayed", "audio_first", "picture_first"] = "normal"


class CameraSpec(_Strict):
    move: CameraMove = "slow_push"
    intensity: Literal["subtle", "normal", "dramatic"] = "subtle"
    anchor: Literal["center", "face_left_third", "object_right", "horizon"] = "center"
    settle_last_sec: float = Field(default=0.0, ge=0)


class GradeSpec(_Strict):
    temperature: Literal["neutral", "warm", "cool"] = "neutral"
    contrast: Literal["soft", "normal", "strong"] = "normal"
    saturation: Literal["restrained", "normal", "rich"] = "normal"
    vignette: Literal["none", "subtle", "strong"] = "none"
    grain: Literal["none", "fine", "visible"] = "none"


# ---------------------------------------------------------------------------
# Visual specs
# ---------------------------------------------------------------------------

class StillVisualSpec(_Strict):
    type: Literal["still"]
    path: str
    fit: Literal["cover", "contain"] = "cover"
    duration_sec: float | None = Field(default=None, gt=0)
    ken_burns: KenBurns | None = None


class MotionVisualSpec(_Strict):
    type: Literal["motion"]
    path: str
    fit: Literal["loop", "trim", "stretch"] = "loop"
    duration_sec: float | None = Field(
        default=None,
        gt=0,
        validation_alias=AliasChoices("duration", "duration_sec"),
    )


class VideoVisualSpec(_Strict):
    type: Literal["video"]
    path: str
    fit: Literal["loop", "trim", "stretch"] = "trim"
    duration_sec: float | None = Field(
        default=None,
        gt=0,
        validation_alias=AliasChoices("duration", "duration_sec"),
    )


class GenerationSpec(_Strict):
    provider: str | None = None
    model: str | None = None
    reference_model: str | None = None
    preset: str | None = None
    prompt: str | None = None
    negative_prompt: str | None = None
    duration_sec: float | None = Field(
        default=None,
        gt=0,
        validation_alias=AliasChoices("duration", "duration_sec"),
    )
    resolution: str | None = None
    size: str | None = None
    voice: str | None = None
    text: str | None = None
    tts_text: str | None = None
    voiceover_direction: str | None = None
    seed: int | None = None

    @field_validator(
        "provider",
        "model",
        "reference_model",
        "preset",
        "prompt",
        "negative_prompt",
        "resolution",
        "size",
        "voice",
        "text",
        "tts_text",
        "voiceover_direction",
    )
    @classmethod
    def _strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


class GeneratedStillSpec(_Strict):
    type: Literal["generated"]
    output: str
    characters: list[str] = Field(default_factory=list)
    generation: GenerationSpec = Field(default_factory=GenerationSpec)


class GeneratedVoiceoverSpec(_Strict):
    type: Literal["generated"]
    output: str
    generation: GenerationSpec = Field(default_factory=GenerationSpec)


class GeneratedMotionVisualSpec(_Strict):
    type: Literal["generated_motion"]
    source: str
    output: str
    fit: Literal["loop", "trim", "stretch"] = "loop"
    duration_sec: float | None = Field(
        default=None,
        gt=0,
        validation_alias=AliasChoices("duration", "duration_sec"),
    )
    generation: GenerationSpec = Field(default_factory=GenerationSpec)


class GeneratedVideoVisualSpec(_Strict):
    type: Literal["generated_video"]
    output: str
    fit: Literal["loop", "trim", "stretch"] = "trim"
    duration_sec: float | None = Field(
        default=None,
        gt=0,
        validation_alias=AliasChoices("duration", "duration_sec"),
    )
    generation: GenerationSpec = Field(default_factory=GenerationSpec)


VisualSpec = Annotated[
    Union[
        StillVisualSpec,
        MotionVisualSpec,
        VideoVisualSpec,
        GeneratedMotionVisualSpec,
        GeneratedVideoVisualSpec,
    ],
    Field(discriminator="type"),
]


# ---------------------------------------------------------------------------
# VisualClipSpec - visual spec fields. Multi-clip timing is anchor-derived.
# ---------------------------------------------------------------------------

class StillVisualClipSpec(_Strict):
    id: str | None = None
    type: Literal["still"]
    path: str
    fit: Literal["cover", "contain"] = "cover"
    ken_burns: KenBurns | None = None
    anchor: str | None = None
    duration_sec: float | None = Field(default=None, gt=0)
    shot_type: Literal["establishing", "medium", "closeup", "insert", "reaction", "detail", "final_hold"] | None = None
    edit: EditSpec | None = None
    camera: CameraSpec | None = None
    grade: GradeSpec | None = None

    @model_validator(mode="before")
    @classmethod
    def _reject_removed_fields(cls, data: Any) -> Any:
        return _reject_removed_visual_fields(data)


class MotionVisualClipSpec(_Strict):
    id: str | None = None
    type: Literal["motion"]
    path: str
    fit: Literal["loop", "trim", "stretch"] = "loop"
    anchor: str | None = None
    duration_sec: float | None = Field(
        default=None,
        gt=0,
        validation_alias=AliasChoices("duration", "duration_sec"),
    )
    shot_type: Literal["establishing", "medium", "closeup", "insert", "reaction", "detail", "final_hold"] | None = None
    edit: EditSpec | None = None
    camera: CameraSpec | None = None
    grade: GradeSpec | None = None

    @model_validator(mode="before")
    @classmethod
    def _reject_removed_fields(cls, data: Any) -> Any:
        return _reject_removed_visual_fields(data)


class VideoVisualClipSpec(_Strict):
    id: str | None = None
    type: Literal["video"]
    path: str
    fit: Literal["loop", "trim", "stretch"] = "trim"
    anchor: str | None = None
    duration_sec: float | None = Field(
        default=None,
        gt=0,
        validation_alias=AliasChoices("duration", "duration_sec"),
    )
    shot_type: Literal["establishing", "medium", "closeup", "insert", "reaction", "detail", "final_hold"] | None = None
    edit: EditSpec | None = None
    camera: CameraSpec | None = None
    grade: GradeSpec | None = None

    @model_validator(mode="before")
    @classmethod
    def _reject_removed_fields(cls, data: Any) -> Any:
        return _reject_removed_visual_fields(data)


class GeneratedMotionVisualClipSpec(_Strict):
    id: str | None = None
    type: Literal["generated_motion"]
    source: str
    output: str
    fit: Literal["loop", "trim", "stretch"] = "loop"
    generation: GenerationSpec = Field(default_factory=GenerationSpec)
    source_generation: GenerationSpec | None = None
    characters: list[str] = Field(default_factory=list)
    anchor: str | None = None
    duration_sec: float | None = Field(
        default=None,
        gt=0,
        validation_alias=AliasChoices("duration", "duration_sec"),
    )
    shot_type: Literal["establishing", "medium", "closeup", "insert", "reaction", "detail", "final_hold"] | None = None
    edit: EditSpec | None = None
    camera: CameraSpec | None = None
    grade: GradeSpec | None = None

    @model_validator(mode="before")
    @classmethod
    def _reject_removed_fields(cls, data: Any) -> Any:
        return _reject_removed_visual_fields(data)


class GeneratedVideoVisualClipSpec(_Strict):
    id: str | None = None
    type: Literal["generated_video"]
    source: str | None = None
    output: str
    fit: Literal["loop", "trim", "stretch"] = "trim"
    generation: GenerationSpec = Field(default_factory=GenerationSpec)
    source_generation: GenerationSpec | None = None
    characters: list[str] = Field(default_factory=list)
    anchor: str | None = None
    duration_sec: float | None = Field(
        default=None,
        gt=0,
        validation_alias=AliasChoices("duration", "duration_sec"),
    )
    shot_type: Literal["establishing", "medium", "closeup", "insert", "reaction", "detail", "final_hold"] | None = None
    edit: EditSpec | None = None
    camera: CameraSpec | None = None
    grade: GradeSpec | None = None

    @model_validator(mode="before")
    @classmethod
    def _reject_removed_fields(cls, data: Any) -> Any:
        return _reject_removed_visual_fields(data)


class GeneratedStillVisualClipSpec(_Strict):
    id: str | None = None
    type: Literal["generated_still"]
    output: str
    fit: Literal["cover", "contain"] = "cover"
    ken_burns: KenBurns | None = None
    characters: list[str] = Field(default_factory=list)
    generation: GenerationSpec = Field(default_factory=GenerationSpec)
    anchor: str | None = None
    duration_sec: float | None = Field(default=None, gt=0)
    shot_type: Literal["establishing", "medium", "closeup", "insert", "reaction", "detail", "final_hold"] | None = None
    edit: EditSpec | None = None
    camera: CameraSpec | None = None
    grade: GradeSpec | None = None

    @model_validator(mode="before")
    @classmethod
    def _reject_removed_fields(cls, data: Any) -> Any:
        return _reject_removed_visual_fields(data)


VisualClipSpec = Annotated[
    Union[
        StillVisualClipSpec,
        MotionVisualClipSpec,
        VideoVisualClipSpec,
        GeneratedMotionVisualClipSpec,
        GeneratedVideoVisualClipSpec,
        GeneratedStillVisualClipSpec,
    ],
    Field(discriminator="type"),
]


VoiceoverSpec = str | GeneratedVoiceoverSpec


def _reject_removed_visual_fields(data: Any) -> Any:
    if isinstance(data, dict) and "cue" in data:
        raise ValueError("cue was removed; use anchor or duration_sec timing")
    return data


class AudioMixSpec(_Strict):
    role: Literal[
        "score",
        "music",
        "ambience",
        "ambient",
        "foley",
        "foreground",
        "transition",
        "hit",
    ] = "ambient"
    base_gain_db: float
    duck_under_voiceover: bool = True
    ducked_gain_db: float | None = None
    fade_in_sec: float = Field(default=0.0, ge=0)
    fade_out_sec: float = Field(default=0.0, ge=0)
    priority: Literal["background", "foreground"] = "background"


class TextOverlaySpec(_Strict):
    text: str
    start_sec: float = 0.0
    duration_sec: float | None = None
    kind: Literal["title", "caption", "label"] = "caption"
    position: Literal["center", "lower", "upper"] = "lower"

    @field_validator("text")
    @classmethod
    def _text_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("text overlay must not be empty")
        return v

    @model_validator(mode="after")
    def _duration_positive(self):
        if self.start_sec < 0:
            raise ValueError("text overlay start_sec must be >= 0")
        if self.duration_sec is not None and self.duration_sec <= 0:
            raise ValueError("text overlay duration_sec must be > 0")
        return self


class PresentationHintSpec(_Strict):
    profile: Literal[
        "news",
        "documentary",
        "storytelling",
        "finance",
        "tech_review",
        "education",
        "sports",
    ] | None = None
    headline: str | None = None
    supporting_line: str | None = None
    highlight: str | None = None
    highlight_kind: Literal["callout", "quote", "number", "location", "fact"] | None = None
    highlight_anchor: str | None = None

    @field_validator("profile", mode="before")
    @classmethod
    def _normalise_profile(cls, value: Any) -> Any:
        if not isinstance(value, str):
            return value
        normalized = value.strip().lower().replace("-", "_")
        aliases = {
            "general_news": "news",
            "current_affairs": "news",
            "reported_update": "news",
            "news_report": "news",
            "market_explainer": "finance",
            "macro": "finance",
            "macroeconomic": "finance",
            "microeconomic": "finance",
            "economics": "finance",
            "business": "finance",
            "markets": "finance",
            "documentary_narrative": "documentary",
            "long_form_narrative": "storytelling",
            "narrative": "storytelling",
            "story": "storytelling",
            "tech": "tech_review",
            "technology": "tech_review",
            "product_review": "tech_review",
            "explainer": "education",
            "educational_explainer": "education",
            "educational": "education",
            "sports_report": "sports",
            "sport": "sports",
        }
        return aliases.get(normalized, normalized)

    @field_validator(
        "headline",
        "supporting_line",
        "highlight",
        "highlight_anchor",
    )
    @classmethod
    def _strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        return stripped or None


# ---------------------------------------------------------------------------
# Scene spec - accepts singular visual OR plural visuals; normalizes to visuals.
# We use a mode="before" validator on the raw dict so we can mutate before
# Pydantic constructs the frozen model.
# ---------------------------------------------------------------------------

class SceneSpec(_Strict):
    id: str
    duration_sec: float | None = Field(default=None, gt=0)
    presentation: PresentationHintSpec | None = None
    voiceover: VoiceoverSpec | None = None
    characters: list[str] = Field(default_factory=list)
    still: GeneratedStillSpec | None = None
    visuals: list[VisualClipSpec]
    transition_in: Literal[
        "cut", "fade", "dissolve",
        "wipe_left", "wipe_right", "slide_left", "slide_right",
    ] | None = None
    title_card: str | TextOverlaySpec | None = None
    text_overlays: list[TextOverlaySpec] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _normalise_visuals(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        if "pace" in data:
            raise ValueError("pace was removed; use visual clip anchors or duration_sec timing")
        has_singular = "visual" in data and data["visual"] is not None
        has_plural = "visuals" in data and data["visuals"] is not None

        if has_singular and has_plural:
            raise ValueError(
                "Scene may not specify both 'visual' and 'visuals'; use one or the other."
            )
        if not has_singular and not has_plural:
            raise ValueError(
                "Scene must specify either 'visual' (singular) or 'visuals' (list)."
            )

        if has_singular:
            singular_raw = data["visual"]
            if not isinstance(singular_raw, dict):
                raise ValueError(
                    "Scene 'visual' must be a mapping with at least 'type' and 'path'; "
                    f"got {type(singular_raw).__name__}"
                )
            # Wrap the singular visual in a one-element list.
            singular = dict(singular_raw)
            data = dict(data)
            data["visuals"] = [singular]
            del data["visual"]

        return data


# ---------------------------------------------------------------------------
# Music spec
# ---------------------------------------------------------------------------

class MusicSpec(_Strict):
    path: str
    role: Literal["bed", "timed"] = "timed"
    start_scene_id: str | None = None
    end_scene_id: str | None = None
    mix: AudioMixSpec
    loop: bool = False
    start_sec: float | None = Field(default=None, ge=0)
    duration_sec: float | None = Field(default=None, gt=0)
    generation: GenerationSpec = Field(default_factory=GenerationSpec)

    @model_validator(mode="before")
    @classmethod
    def _normalise_legacy_volume(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        volume_db = data.pop("volume_db", None)
        if data.get("mix") is None:
            data["mix"] = {
                "role": "score",
                "base_gain_db": -16.0 if volume_db is None else volume_db,
                "duck_under_voiceover": True,
            }
        if "loop" not in data:
            data["loop"] = True
        return data

    @property
    def volume_db(self) -> float:
        return self.mix.base_gain_db


class SoundEffectSpec(_Strict):
    path: str
    start_clip_id: str | None = None
    end_clip_id: str | None = None
    mix: AudioMixSpec
    start_sec: float = Field(default=0.0, ge=0)
    duration_sec: float | None = Field(default=None, gt=0)
    loop: bool = False
    prompt_influence: float | None = Field(default=None, ge=0.0, le=1.0)
    generation: GenerationSpec = Field(default_factory=GenerationSpec)

    @model_validator(mode="before")
    @classmethod
    def _normalise_legacy_volume(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        volume_db = data.pop("volume_db", None)
        if data.get("mix") is None:
            data["mix"] = {
                "role": "ambient",
                "base_gain_db": -12.0 if volume_db is None else volume_db,
                "duck_under_voiceover": True,
            }
        return data

    @property
    def volume_db(self) -> float:
        return self.mix.base_gain_db


class AmbienceSpec(_Strict):
    path: str
    start_scene_id: str | None = None
    end_scene_id: str | None = None
    mix: AudioMixSpec
    start_sec: float = Field(default=0.0, ge=0)
    duration_sec: float | None = Field(default=None, gt=0)
    starts_before_scene_sec: float = Field(default=0.0, ge=0)
    ends_after_scene_sec: float = Field(default=0.0, ge=0)
    loop: bool = True
    generation: GenerationSpec = Field(default_factory=GenerationSpec)

    @model_validator(mode="before")
    @classmethod
    def _normalise_legacy_volume(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        volume_db = data.pop("volume_db", None)
        if data.get("mix") is None:
            data["mix"] = {
                "role": "ambient",
                "base_gain_db": -18.0 if volume_db is None else volume_db,
                "duck_under_voiceover": True,
                "ducked_gain_db": -28.0,
                "fade_in_sec": 1.0,
                "fade_out_sec": 1.5,
                "priority": "background",
            }
        return data

    @property
    def volume_db(self) -> float:
        return self.mix.base_gain_db


# ---------------------------------------------------------------------------
# Audio spec - music/sound_effects/ambience accept None | single dict | list.
# ---------------------------------------------------------------------------

class VoiceoverCleanupSpec(_Strict):
    enabled: bool = False
    highpass_hz: float = Field(default=80.0, gt=0)
    noise_floor_db: float = -25.0


class AudioSpec(_Strict):
    music: list[MusicSpec] = Field(default_factory=list)
    sound_effects: list[SoundEffectSpec] = Field(default_factory=list)
    ambience: list[AmbienceSpec] = Field(default_factory=list)
    voiceover_gain_db: float = 0.0
    voiceover_cleanup: VoiceoverCleanupSpec = Field(default_factory=VoiceoverCleanupSpec)

    @model_validator(mode="before")
    @classmethod
    def _normalise_audio_lists(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        if "sfx" in data and "sound_effects" not in data:
            data["sound_effects"] = data.pop("sfx")
        for key in ("music", "sound_effects", "ambience"):
            raw = data.get(key, None)
            if raw is None:
                data[key] = []
            elif isinstance(raw, dict):
                data[key] = [raw]
        return data


# ---------------------------------------------------------------------------
# Intro/outro, output, manifest root
# ---------------------------------------------------------------------------

class IntroOutroSpec(_Strict):
    visual: str
    duration_sec: float = Field(gt=0)
    voiceover: str | None = None


class OutputSpec(_Strict):
    resolution: str
    framerate: int = Field(gt=0)
    format: Literal["mp4"]
    codec: Literal["h264"]
    transition_dur_sec: float = Field(default=0.3, ge=0)
    style: Literal["standard", "cinematic", "documentary", "shorts"] = "standard"
    ken_burns_quality: Literal["standard", "premium"] = "standard"
    render_quality: Literal["draft", "balanced", "premium", "master"] = "premium"
    default_ken_burns: KenBurns | None = None

    @field_validator("resolution")
    @classmethod
    def _check_resolution(cls, v: str) -> str:
        if not _RESOLUTION_RE.match(v):
            raise ValueError(f"resolution must match WxH (e.g., 1920x1080), got {v!r}")
        return v


class AssetGenerationDefaults(_Strict):
    provider: str | None = None
    model: str | None = None
    reference_model: str | None = None
    preset: str | None = None
    duration_sec: float | None = Field(
        default=None,
        gt=0,
        validation_alias=AliasChoices("duration", "duration_sec"),
    )
    resolution: str | None = None
    size: str | None = None
    voice: str | None = None


class GenerationDefaultsSpec(_Strict):
    stills: AssetGenerationDefaults = Field(default_factory=AssetGenerationDefaults)
    motion: AssetGenerationDefaults = Field(default_factory=AssetGenerationDefaults)
    video: AssetGenerationDefaults = Field(default_factory=AssetGenerationDefaults)
    voiceover: AssetGenerationDefaults = Field(default_factory=AssetGenerationDefaults)
    music: AssetGenerationDefaults = Field(default_factory=AssetGenerationDefaults)
    sfx: AssetGenerationDefaults = Field(default_factory=AssetGenerationDefaults)


class ManifestGenerationSpec(_Strict):
    defaults: GenerationDefaultsSpec = Field(default_factory=GenerationDefaultsSpec)


class ManifestProvenanceSpec(_Strict):
    source_plan: str
    plan_hash: str
    approved_at: str | None = None
    compiled_at: str
    planner_mode: str | None = None


class ManifestModel(_Strict):
    version: Literal[1]
    title: str
    slug: str
    output: OutputSpec
    provenance: ManifestProvenanceSpec | None = None
    generation: ManifestGenerationSpec = Field(default_factory=ManifestGenerationSpec)
    scenes: list[SceneSpec] = Field(min_length=1)
    audio: AudioSpec = Field(default_factory=AudioSpec)
    intro: IntroOutroSpec | None = None
    outro: IntroOutroSpec | None = None

    @field_validator("slug")
    @classmethod
    def _check_slug(cls, v: str) -> str:
        if not re.match(r"^[a-z0-9][a-z0-9-]*$", v):
            raise ValueError(f"slug must be lowercase-kebab-case, got {v!r}")
        return v

    @model_validator(mode="after")
    def _normalise_legacy_music_timing(self):
        music = _normalise_music_timing(self.audio.music, self.scenes)
        if music != self.audio.music:
            object.__setattr__(
                self,
                "audio",
                self.audio.model_copy(update={"music": music}),
            )
        return self


def _normalise_music_timing(
    cues: list[MusicSpec],
    scenes: list[SceneSpec],
) -> list[MusicSpec]:
    if not cues:
        return cues
    total = _manifest_hint_music_end(scenes)
    timed = [
        cue.model_copy(update={"start_sec": cue.start_sec if cue.start_sec is not None else 0.0})
        for cue in cues
        if cue.role == "timed"
    ]
    timed = sorted(timed, key=lambda cue: cue.start_sec or 0.0)
    timed = [_music_with_default_duration(cue, total, timed) for cue in timed]
    bed_cues = [cue for cue in cues if cue.role == "bed"]
    if not bed_cues:
        return [
            _music_with_default_duration(cue, total, timed)
            for cue in cues
        ]

    output: list[MusicSpec] = []
    for cue in cues:
        if cue.role != "bed":
            output.append(_music_with_default_duration(
                cue.model_copy(update={"start_sec": cue.start_sec if cue.start_sec is not None else 0.0}),
                total,
                timed,
            ))
            continue
        output.extend(_bed_segments(cue, total, timed))
    return sorted(
        [cue for cue in output if cue.duration_sec is None or cue.duration_sec > 0],
        key=lambda cue: (cue.start_sec or 0.0, 0 if cue.role == "timed" else 1),
    )


def _music_with_default_duration(
    cue: MusicSpec,
    total: float | None,
    timed: list[MusicSpec],
) -> MusicSpec:
    start = cue.start_sec if cue.start_sec is not None else 0.0
    if cue.duration_sec is not None or total is None:
        return cue.model_copy(update={"start_sec": start})
    later_starts = [
        other.start_sec or 0.0
        for other in timed
        if (other.start_sec or 0.0) > start
    ]
    end = min(later_starts, default=total)
    return cue.model_copy(update={"start_sec": start, "duration_sec": max(0.0, round(end - start, 2))})


def _bed_segments(
    cue: MusicSpec,
    total: float | None,
    timed: list[MusicSpec],
) -> list[MusicSpec]:
    if cue.start_sec is not None or cue.duration_sec is not None or total is None:
        return [_music_with_default_duration(cue, total, timed)]
    blockers = [
        (timed_cue.start_sec or 0.0, (timed_cue.start_sec or 0.0) + float(timed_cue.duration_sec or 0.0))
        for timed_cue in timed
        if timed_cue.duration_sec is not None
    ]
    segments = [(0.0, total)]
    for block_start, block_end in sorted(blockers):
        next_segments: list[tuple[float, float]] = []
        for segment_start, segment_end in segments:
            if block_end <= segment_start or block_start >= segment_end:
                next_segments.append((segment_start, segment_end))
                continue
            if segment_start < block_start:
                next_segments.append((segment_start, min(block_start, segment_end)))
            if block_end < segment_end:
                next_segments.append((max(block_end, segment_start), segment_end))
        segments = next_segments
    return [
        cue.model_copy(update={
            "start_sec": round(start, 2),
            "duration_sec": round(end - start, 2),
        })
        for start, end in segments
        if round(end - start, 2) > 0
    ]


def _manifest_hint_duration(scenes: list[SceneSpec]) -> float | None:
    total = 0.0
    for scene in scenes:
        if scene.duration_sec is not None:
            total += scene.duration_sec
            continue
        durations = [clip.duration_sec for clip in scene.visuals]
        if durations and all(duration is not None for duration in durations):
            total += sum(float(duration) for duration in durations)
            continue
        return None
    return round(total, 2)


def _manifest_hint_music_end(scenes: list[SceneSpec]) -> float | None:
    total = _manifest_hint_duration(scenes)
    if total is None or not scenes:
        return total
    final_scene = scenes[-1]
    if len(final_scene.visuals) < 2:
        return total
    durations = [clip.duration_sec for clip in final_scene.visuals]
    if not durations or any(duration is None for duration in durations):
        return total
    final_shot_duration = float(durations[-1] or 0.0)
    return round(max(0.0, total - final_shot_duration), 2)


def load_manifest(path: Path) -> ManifestModel:
    """Load and validate a manifest YAML file. Raises ValidationError on invalid input."""
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    from obify.core.channel import load_channel_defaults, merge_manifest_with_channel_defaults
    data = merge_manifest_with_channel_defaults(data, load_channel_defaults(path.parent))
    return ManifestModel.model_validate(data)
