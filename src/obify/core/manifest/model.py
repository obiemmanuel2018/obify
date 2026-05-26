import re
from pathlib import Path
from typing import Annotated, Any, Literal, Union

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


_RESOLUTION_RE = re.compile(r"^\d{3,5}x\d{3,5}$")
_DEFAULT_BED_VOLUME_DB = -16.0
_DEFAULT_TIMED_VOLUME_DB = -14.0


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
    source_generation: GenerationSpec | None = None
    characters: list[str] = Field(default_factory=list)
    anchor: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _reject_cue_field(cls, data):
        if isinstance(data, dict) and "cue" in data:
            raise ValueError(
                "the 'cue' field has been removed. Use visual duration_sec "
                "for exact timing, or omit duration_sec and let Obify infer timing."
            )
        return data


class GeneratedStillVisualClipSpec(_Strict):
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
    duration_sec: float | None = Field(default=None, gt=0)
    generation: GenerationSpec = Field(default_factory=GenerationSpec)
    anchor: str | None = None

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
    Union[StillVisualClipSpec, MotionVisualClipSpec, GeneratedMotionVisualClipSpec, GeneratedStillVisualClipSpec],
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
    role: Literal["bed", "timed"] = "timed"
    scene_id: str | None = None
    volume_db: float | None = None
    loop: bool = False
    start_sec: float = Field(default=0.0, ge=0)
    duration_sec: float | None = Field(default=None, gt=0)
    generation: GenerationSpec = Field(default_factory=GenerationSpec)


class SoundEffectSpec(_Strict):
    path: str
    scene_id: str | None = None
    volume_db: float = -10.0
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

    @model_validator(mode="before")
    @classmethod
    def _normalise_role_based_music(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        audio = data.get("audio")
        if not isinstance(audio, dict):
            return data
        music = audio.get("music")
        if music is None:
            return data
        music_list = [music] if isinstance(music, dict) else music
        if not isinstance(music_list, list):
            return data

        music_end_sec = _manifest_music_end_sec(data)
        if music_end_sec <= 0:
            return data

        normalized = _normalize_music_windows(music_list, music_end_sec)
        data = dict(data)
        audio = dict(audio)
        audio["music"] = normalized
        data["audio"] = audio
        return data

    @field_validator("slug")
    @classmethod
    def _check_slug(cls, v: str) -> str:
        if not re.match(r"^[a-z0-9][a-z0-9-]*$", v):
            raise ValueError(f"slug must be lowercase-kebab-case, got {v!r}")
        return v


def _manifest_music_end_sec(data: dict[str, Any]) -> float:
    intro = data.get("intro") or {}
    intro_duration = _duration_from_mapping(intro)
    scenes = data.get("scenes") or []
    scenes_duration = sum(_scene_duration_sec(scene) for scene in scenes if isinstance(scene, dict))
    final_shot_start = _final_shot_start_sec(scenes, offset=intro_duration)
    if final_shot_start is not None:
        return final_shot_start
    outro = data.get("outro") or {}
    return round(intro_duration + scenes_duration + _duration_from_mapping(outro), 2)


def _normalize_music_windows(cues: list[Any], music_end_sec: float) -> list[Any]:
    dict_cues = [cue for cue in cues if isinstance(cue, dict)]
    if len(dict_cues) != len(cues):
        return cues
    dict_cues = [
        {
            **cue,
            "_order": index,
            "_start_sec_omitted": "start_sec" not in cue,
            "_loop_explicit": "loop" in cue,
        }
        for index, cue in enumerate(dict_cues)
    ]
    chronological = [
        cue for _, cue in sorted(
            enumerate(dict_cues),
            key=lambda item: (_sort_start_sec(item[1]), item[0]),
        )
    ]
    bed_cues = [cue for cue in chronological if cue.get("role", "timed") == "bed"]
    timed_cues = [cue for cue in chronological if cue.get("role", "timed") == "timed"]

    output: list[dict[str, Any]] = []
    timed_windows = [
        _timed_music_window(cue, chronological, music_end_sec)
        for cue in timed_cues
    ]
    timed_windows = [cue for cue in timed_windows if float(cue.get("duration_sec") or 0.0) > 0]

    for index, cue in enumerate(bed_cues):
        start_sec = _bed_start_sec(cue, timed_windows)
        next_bed_start = (
            _bed_start_sec(bed_cues[index + 1], timed_windows)
            if index + 1 < len(bed_cues)
            else music_end_sec
        )
        end_sec = min(next_bed_start, music_end_sec)
        blockers = [(_cue_start_sec(c), _cue_end_sec(c)) for c in timed_windows]
        for segment_start, segment_end in _subtract_windows(start_sec, end_sec, blockers):
            payload = _public_music_payload(cue)
            payload["start_sec"] = round(segment_start, 2)
            payload["duration_sec"] = round(segment_end - segment_start, 2)
            payload["volume_db"] = _music_volume_db(cue)
            if not cue.get("_loop_explicit"):
                payload["loop"] = True
            output.append(payload)

    output.extend(_public_music_payload(cue) for cue in timed_windows)
    return sorted(
        [cue for cue in output if float(cue.get("duration_sec") or 0.0) > 0],
        key=lambda cue: (_cue_start_sec(cue), _role_sort(cue)),
    )


def _timed_music_window(
    cue: dict[str, Any],
    chronological: list[dict[str, Any]],
    music_end_sec: float,
) -> dict[str, Any]:
    payload = dict(cue)
    payload["volume_db"] = _music_volume_db(cue)
    start_sec = _cue_start_sec(payload)
    if payload.get("duration_sec") is None:
        later_starts = [
            _cue_start_sec(other)
            for other in chronological
            if _cue_start_sec(other) > start_sec
        ]
        payload["duration_sec"] = round(min(later_starts, default=music_end_sec) - start_sec, 2)
    payload["loop"] = True
    _cap_music_window(payload, music_end_sec)
    return payload


def _bed_start_sec(cue: dict[str, Any], timed_windows: list[dict[str, Any]]) -> float:
    if not cue.get("_start_sec_omitted"):
        return _cue_start_sec(cue)
    cue_order = int(cue.get("_order") or 0)
    previous_timed = [
        timed
        for timed in timed_windows
        if int(timed.get("_order") or 0) < cue_order
    ]
    if not previous_timed:
        return 0.0
    return max(_cue_end_sec(timed) for timed in previous_timed)


def _subtract_windows(
    start_sec: float,
    end_sec: float,
    blockers: list[tuple[float, float]],
) -> list[tuple[float, float]]:
    segments = [(start_sec, end_sec)]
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
        (round(segment_start, 2), round(segment_end, 2))
        for segment_start, segment_end in segments
        if round(segment_end - segment_start, 2) > 0
    ]


def _cap_music_window(payload: dict[str, Any], music_end_sec: float) -> None:
    start_sec = min(_cue_start_sec(payload), music_end_sec)
    duration_sec = min(
        float(payload.get("duration_sec") or 0.0),
        max(0.0, music_end_sec - start_sec),
    )
    payload["start_sec"] = round(start_sec, 2)
    payload["duration_sec"] = round(duration_sec, 2)


def _sort_start_sec(cue: dict[str, Any]) -> float:
    if cue.get("role", "timed") == "bed" and cue.get("_start_sec_omitted"):
        return 0.0
    return _cue_start_sec(cue)


def _public_music_payload(cue: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in cue.items()
        if not key.startswith("_")
    }


def _music_volume_db(cue: dict[str, Any]) -> float:
    if cue.get("volume_db") is not None:
        return float(cue["volume_db"])
    if cue.get("role", "timed") == "bed":
        return _DEFAULT_BED_VOLUME_DB
    return _DEFAULT_TIMED_VOLUME_DB


def _final_shot_start_sec(scenes: list[Any], *, offset: float) -> float | None:
    scene_dicts = [scene for scene in scenes if isinstance(scene, dict)]
    if not scene_dicts:
        return None
    total_before_final_scene = offset + sum(_scene_duration_sec(scene) for scene in scene_dicts[:-1])
    final_visuals = scene_dicts[-1].get("visuals") or []
    if len(final_visuals) < 2:
        return None
    start_in_final_scene = sum(
        _duration_from_mapping(visual)
        for visual in final_visuals[:-1]
        if isinstance(visual, dict)
    )
    final_shot_start = round(total_before_final_scene + start_in_final_scene, 2)
    return final_shot_start if final_shot_start > 0 else None


def _scene_duration_sec(scene: dict[str, Any]) -> float:
    visuals = scene.get("visuals") or []
    return round(sum(_duration_from_mapping(visual) for visual in visuals if isinstance(visual, dict)), 2)


def _duration_from_mapping(value: Any) -> float:
    if not isinstance(value, dict):
        return 0.0
    return float(value.get("duration_sec") or 0.0)


def _cue_start_sec(cue: dict[str, Any]) -> float:
    return float(cue.get("start_sec") or 0.0)


def _cue_end_sec(cue: dict[str, Any]) -> float:
    return _cue_start_sec(cue) + float(cue.get("duration_sec") or 0.0)


def _role_sort(cue: dict[str, Any]) -> int:
    return {"bed": 0, "timed": 1}.get(cue.get("role", "timed"), 2)


def load_manifest(path: Path) -> ManifestModel:
    """Load and validate a manifest YAML file. Raises ValidationError on invalid input."""
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    from obify.core.channel import load_channel_defaults, merge_manifest_with_channel_defaults
    data = merge_manifest_with_channel_defaults(data, load_channel_defaults(path.parent))
    return ManifestModel.model_validate(data)
