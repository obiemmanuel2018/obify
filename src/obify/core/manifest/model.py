import re
from pathlib import Path
from typing import Annotated, Any, Literal, Union

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


_RESOLUTION_RE = re.compile(r"^\d{3,5}x\d{3,5}$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class EditSpec(_Strict):
    emphasis: Literal["low", "medium", "high"] = "medium"
    hold_after_sec: float = Field(default=0.0, ge=0)
    silence_after_sec: float = Field(default=0.0, ge=0)
    cut_style: Literal["normal", "hard", "soft", "delayed", "audio_first", "picture_first"] = "normal"


class CameraSpec(_Strict):
    move: Literal["slow_push", "pull_back", "pan", "drift", "locked", "settle"] = "slow_push"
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
    ken_burns: Literal[
        "slow_zoom_in", "slow_zoom_out", "pan_left", "pan_right",
        "subtle_zoom_in", "dramatic_zoom_in", "subtle_zoom_out", "dramatic_zoom_out",
        "subtle_pan_left", "dramatic_pan_left", "subtle_pan_right", "dramatic_pan_right",
        "zoom_in_hold", "zoom_out_hold", "pan_left_settle", "pan_right_settle",
        "pan_up", "pan_down", "hold",
    ] | None = None


class MotionVisualSpec(_Strict):
    type: Literal["motion"]
    path: str
    fit: Literal["loop", "trim", "stretch"] = "loop"
    duration_sec: float | None = Field(default=None, gt=0)


class GenerationSpec(_Strict):
    provider: str | None = None
    model: str | None = None
    preset: str | None = None
    prompt: str | None = None
    negative_prompt: str | None = None
    duration_sec: float | None = Field(default=None, gt=0)
    resolution: str | None = None
    size: str | None = None
    voice: str | None = None
    text: str | None = None
    voiceover_direction: str | None = None
    seed: int | None = None

    @field_validator(
        "provider",
        "model",
        "preset",
        "prompt",
        "negative_prompt",
        "resolution",
        "size",
        "voice",
        "text",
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
    duration_sec: float | None = Field(default=None, gt=0)
    generation: GenerationSpec = Field(default_factory=GenerationSpec)


VisualSpec = Annotated[
    Union[StillVisualSpec, MotionVisualSpec, GeneratedMotionVisualSpec],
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
    ken_burns: Literal[
        "slow_zoom_in", "slow_zoom_out", "pan_left", "pan_right",
        "subtle_zoom_in", "dramatic_zoom_in", "subtle_zoom_out", "dramatic_zoom_out",
        "subtle_pan_left", "dramatic_pan_left", "subtle_pan_right", "dramatic_pan_right",
        "zoom_in_hold", "zoom_out_hold", "pan_left_settle", "pan_right_settle",
        "pan_up", "pan_down", "hold",
    ] | None = None
    anchor: str | None = None
    duration_sec: float | None = Field(default=None, gt=0)
    shot_type: Literal["establishing", "medium", "closeup", "insert", "reaction", "detail", "final_hold"] | None = None
    edit: EditSpec | None = None
    camera: CameraSpec | None = None
    grade: GradeSpec | None = None


class MotionVisualClipSpec(_Strict):
    id: str | None = None
    type: Literal["motion"]
    path: str
    fit: Literal["loop", "trim", "stretch"] = "loop"
    anchor: str | None = None
    duration_sec: float | None = Field(default=None, gt=0)
    shot_type: Literal["establishing", "medium", "closeup", "insert", "reaction", "detail", "final_hold"] | None = None
    edit: EditSpec | None = None
    camera: CameraSpec | None = None
    grade: GradeSpec | None = None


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
    duration_sec: float | None = Field(default=None, gt=0)
    shot_type: Literal["establishing", "medium", "closeup", "insert", "reaction", "detail", "final_hold"] | None = None
    edit: EditSpec | None = None
    camera: CameraSpec | None = None
    grade: GradeSpec | None = None


class GeneratedStillVisualClipSpec(_Strict):
    id: str | None = None
    type: Literal["generated_still"]
    output: str
    fit: Literal["cover", "contain"] = "cover"
    ken_burns: Literal[
        "slow_zoom_in", "slow_zoom_out", "pan_left", "pan_right",
        "subtle_zoom_in", "dramatic_zoom_in", "subtle_zoom_out", "dramatic_zoom_out",
        "subtle_pan_left", "dramatic_pan_left", "subtle_pan_right", "dramatic_pan_right",
        "zoom_in_hold", "zoom_out_hold", "pan_left_settle", "pan_right_settle",
        "pan_up", "pan_down", "hold",
    ] | None = None
    characters: list[str] = Field(default_factory=list)
    generation: GenerationSpec = Field(default_factory=GenerationSpec)
    anchor: str | None = None
    duration_sec: float | None = Field(default=None, gt=0)
    shot_type: Literal["establishing", "medium", "closeup", "insert", "reaction", "detail", "final_hold"] | None = None
    edit: EditSpec | None = None
    camera: CameraSpec | None = None
    grade: GradeSpec | None = None


VisualClipSpec = Annotated[
    Union[StillVisualClipSpec, MotionVisualClipSpec, GeneratedMotionVisualClipSpec, GeneratedStillVisualClipSpec],
    Field(discriminator="type"),
]


VoiceoverSpec = str | GeneratedVoiceoverSpec


class AudioMixSpec(_Strict):
    role: Literal["score", "music", "ambient", "foley", "foreground", "transition", "hit"] = "ambient"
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


# ---------------------------------------------------------------------------
# Scene spec - accepts singular visual OR plural visuals; normalizes to visuals.
# We use a mode="before" validator on the raw dict so we can mutate before
# Pydantic constructs the frozen model.
# ---------------------------------------------------------------------------

class SceneSpec(_Strict):
    id: str
    duration_sec: float | None = Field(default=None, gt=0)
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


# ---------------------------------------------------------------------------
# Audio spec - music/sound_effects accept None | single dict | list.
# ---------------------------------------------------------------------------

class VoiceoverCleanupSpec(_Strict):
    enabled: bool = False
    highpass_hz: float = Field(default=80.0, gt=0)
    noise_floor_db: float = -25.0


class AudioSpec(_Strict):
    music: list[MusicSpec] = Field(default_factory=list)
    sound_effects: list[SoundEffectSpec] = Field(default_factory=list)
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
        for key in ("music", "sound_effects"):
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
    default_ken_burns: Literal[
        "slow_zoom_in", "slow_zoom_out", "pan_left", "pan_right",
        "subtle_zoom_in", "dramatic_zoom_in", "subtle_zoom_out", "dramatic_zoom_out",
        "subtle_pan_left", "dramatic_pan_left", "subtle_pan_right", "dramatic_pan_right",
        "zoom_in_hold", "zoom_out_hold", "pan_left_settle", "pan_right_settle",
        "pan_up", "pan_down", "hold",
    ] | None = None

    @field_validator("resolution")
    @classmethod
    def _check_resolution(cls, v: str) -> str:
        if not _RESOLUTION_RE.match(v):
            raise ValueError(f"resolution must match WxH (e.g., 1920x1080), got {v!r}")
        return v


class AssetGenerationDefaults(_Strict):
    provider: str | None = None
    model: str | None = None
    preset: str | None = None
    duration_sec: float | None = Field(default=None, gt=0)
    resolution: str | None = None
    size: str | None = None
    voice: str | None = None


class GenerationDefaultsSpec(_Strict):
    stills: AssetGenerationDefaults = Field(default_factory=AssetGenerationDefaults)
    motion: AssetGenerationDefaults = Field(default_factory=AssetGenerationDefaults)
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


def load_manifest(path: Path) -> ManifestModel:
    """Load and validate a manifest YAML file. Raises ValidationError on invalid input."""
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    from obify.core.channel import load_channel_defaults, merge_manifest_with_channel_defaults
    data = merge_manifest_with_channel_defaults(data, load_channel_defaults(path.parent))
    return ManifestModel.model_validate(data)
