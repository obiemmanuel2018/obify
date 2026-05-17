import re
from pathlib import Path
from typing import Annotated, Any, Literal, Union

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


_RESOLUTION_RE = re.compile(r"^\d{3,5}x\d{3,5}$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# ---------------------------------------------------------------------------
# Visual specs (plain, no duration - used only for internal backward compat)
# ---------------------------------------------------------------------------

class StillVisualSpec(_Strict):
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


class MotionVisualSpec(_Strict):
    type: Literal["motion"]
    path: str
    fit: Literal["loop", "trim", "stretch"] = "loop"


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
    generation: GenerationSpec = Field(default_factory=GenerationSpec)


VisualSpec = Annotated[
    Union[StillVisualSpec, MotionVisualSpec, GeneratedMotionVisualSpec],
    Field(discriminator="type"),
]


# ---------------------------------------------------------------------------
# VisualClipSpec - visual spec fields + optional explicit duration
# ---------------------------------------------------------------------------

class StillVisualClipSpec(_Strict):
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
    duration_sec: float | None = Field(default=None, gt=0)

    @model_validator(mode="before")
    @classmethod
    def _reject_cue_field(cls, data):
        if isinstance(data, dict) and "cue" in data:
            raise ValueError(
                "the 'cue' field has been removed. Use visual duration_sec "
                "for exact timing, or omit duration_sec and let Obify infer timing."
            )
        return data


class MotionVisualClipSpec(_Strict):
    type: Literal["motion"]
    path: str
    fit: Literal["loop", "trim", "stretch"] = "loop"
    duration_sec: float | None = Field(default=None, gt=0)

    @model_validator(mode="before")
    @classmethod
    def _reject_cue_field(cls, data):
        if isinstance(data, dict) and "cue" in data:
            raise ValueError(
                "the 'cue' field has been removed. Use visual duration_sec "
                "for exact timing, or omit duration_sec and let Obify infer timing."
            )
        return data


class GeneratedMotionVisualClipSpec(_Strict):
    type: Literal["generated_motion"]
    source: str
    output: str
    fit: Literal["loop", "trim", "stretch"] = "loop"
    duration_sec: float | None = Field(default=None, gt=0)
    generation: GenerationSpec = Field(default_factory=GenerationSpec)

    @model_validator(mode="before")
    @classmethod
    def _reject_cue_field(cls, data):
        if isinstance(data, dict) and "cue" in data:
            raise ValueError(
                "the 'cue' field has been removed. Use visual duration_sec "
                "for exact timing, or omit duration_sec and let Obify infer timing."
            )
        return data


VisualClipSpec = Annotated[
    Union[StillVisualClipSpec, MotionVisualClipSpec, GeneratedMotionVisualClipSpec],
    Field(discriminator="type"),
]


VoiceoverSpec = str | GeneratedVoiceoverSpec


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
    voiceover: VoiceoverSpec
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
            raise ValueError(
                "the 'pace' field has been removed. Set visual duration_sec for "
                "manual timing, or omit duration_sec and let Obify infer timing."
            )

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
            # Inject duration_sec=None so it's a VisualClipSpec dict.
            singular = dict(singular_raw)
            singular.setdefault("duration_sec", None)
            data = dict(data)
            data["visuals"] = [singular]
            del data["visual"]

        return data


# ---------------------------------------------------------------------------
# Music spec
# ---------------------------------------------------------------------------

class MusicSpec(_Strict):
    path: str
    volume_db: float
    loop: bool = False
    start_sec: float = Field(default=0.0, ge=0)
    duration_sec: float = Field(gt=0)


# ---------------------------------------------------------------------------
# Audio spec - music accepts None | single dict | list; normalizes to list.
# ---------------------------------------------------------------------------

class VoiceoverCleanupSpec(_Strict):
    enabled: bool = False
    highpass_hz: float = Field(default=80.0, gt=0)
    noise_floor_db: float = -25.0


class AudioSpec(_Strict):
    music: list[MusicSpec] = Field(default_factory=list)
    voiceover_gain_db: float = 0.0
    voiceover_cleanup: VoiceoverCleanupSpec = Field(default_factory=VoiceoverCleanupSpec)

    @model_validator(mode="before")
    @classmethod
    def _normalise_music(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        music = data.get("music", None)
        if music is None:
            data = dict(data)
            data["music"] = []
        elif isinstance(music, dict):
            data = dict(data)
            data["music"] = [music]
        # else: already a list - leave it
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


class ManifestGenerationSpec(_Strict):
    defaults: GenerationDefaultsSpec = Field(default_factory=GenerationDefaultsSpec)


class ManifestModel(_Strict):
    version: Literal[1]
    title: str
    slug: str
    output: OutputSpec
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
