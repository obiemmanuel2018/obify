from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal


AssetKind = Literal["voiceover", "still", "motion", "video", "music", "sfx"]


@dataclass(frozen=True)
class AudioMixPlan:
    role: str
    base_gain_db: float
    duck_under_voiceover: bool = True
    ducked_gain_db: float | None = None
    fade_in_sec: float = 0.0
    fade_out_sec: float = 0.0
    priority: str = "background"


@dataclass(frozen=True)
class PlannedAsset:
    kind: AssetKind
    output: str
    prompt: str | None = None
    text: str | None = None
    tts_text: str | None = None
    voiceover_direction: str | None = None
    source: str | None = None
    duration: str | None = None
    provider: str | None = None
    model: str | None = None
    mix: AudioMixPlan | None = None


@dataclass(frozen=True)
class MusicArcPlan:
    id: str
    output: str
    prompt: str
    start_scene_id: str
    end_scene_id: str
    purpose: str | None = None
    duck_under_voiceover: bool = True
    provider: str | None = None
    model: str | None = None
    mix: AudioMixPlan | None = None


@dataclass(frozen=True)
class SfxCuePlan:
    id: str
    output: str
    prompt: str
    start_clip_id: str
    end_clip_id: str | None = None
    prompt_influence: float | None = None
    provider: str | None = None
    model: str | None = None
    mix: AudioMixPlan | None = None


@dataclass(frozen=True)
class AmbienceCuePlan:
    id: str
    output: str
    prompt: str
    start_scene_id: str
    end_scene_id: str | None = None
    starts_before_scene_sec: float = 0.0
    ends_after_scene_sec: float = 0.0
    provider: str | None = None
    model: str | None = None
    mix: AudioMixPlan | None = None


@dataclass(frozen=True)
class PlannedVisualClip:
    id: str
    type: str
    asset: PlannedAsset
    source_asset: PlannedAsset | None = None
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
class ScenePlan:
    id: str
    title: str
    duration: str | None
    voiceover: PlannedAsset | None
    visual_clips: tuple[PlannedVisualClip, ...] = ()
    characters: tuple[str, ...] = ()
    still: PlannedAsset | None = None
    visual_ken_burns: str | None = None
    visual_fit: str | None = None
    transition_in: str | None = None
    audio_intent: str | None = None
    motion: PlannedAsset | None = None
    music: PlannedAsset | None = None
    sfx: PlannedAsset | None = None
    sfx_start_clip_id: str | None = None
    sfx_end_clip_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProductionPlan:
    version: int
    title: str
    slug: str
    source_script: str
    defaults: dict[str, Any]
    scenes: tuple[ScenePlan, ...]
    music_arcs: tuple[MusicArcPlan, ...] = ()
    sfx_cues: tuple[SfxCuePlan, ...] = ()
    ambience_cues: tuple[AmbienceCuePlan, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(asdict(self))


def write_plan_json(plan: ProductionPlan, path: Path) -> None:
    import json

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(plan.to_dict(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def load_plan_json(path: Path) -> ProductionPlan:
    import json

    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: plan JSON must be an object")
    return plan_from_dict(raw)


def plan_from_dict(data: dict[str, Any]) -> ProductionPlan:
    scenes_raw = data.get("scenes")
    if not isinstance(scenes_raw, list):
        raise ValueError("plan JSON must contain a scenes list")
    return ProductionPlan(
        version=int(data.get("version", 1)),
        title=_required_str(data, "title"),
        slug=_required_str(data, "slug"),
        source_script=_required_str(data, "source_script"),
        defaults=_mapping(data.get("defaults")),
        scenes=tuple(_scene_from_dict(scene) for scene in scenes_raw),
        music_arcs=tuple(_music_arc_from_dict(item) for item in _list_of_dicts(data.get("music_arcs"))),
        sfx_cues=tuple(_sfx_cue_from_dict(item) for item in _list_of_dicts(data.get("sfx_cues"))),
        ambience_cues=tuple(_ambience_cue_from_dict(item) for item in _list_of_dicts(data.get("ambience_cues"))),
        metadata=_mapping(data.get("metadata")),
    )


def _scene_from_dict(data: Any) -> ScenePlan:
    if not isinstance(data, dict):
        raise ValueError("each plan scene must be an object")
    return ScenePlan(
        id=_required_str(data, "id"),
        title=_required_str(data, "title"),
        duration=_optional_str(data.get("duration")),
        voiceover=_optional_asset_from_dict(data.get("voiceover"), "voiceover"),
        visual_clips=tuple(_visual_clip_from_dict(item) for item in _list_of_dicts(data.get("visual_clips"))),
        characters=_string_tuple(data.get("characters")),
        still=_optional_asset_from_dict(data.get("still"), "still"),
        visual_ken_burns=_optional_str(data.get("visual_ken_burns")),
        visual_fit=_optional_str(data.get("visual_fit")),
        transition_in=_optional_str(data.get("transition_in")),
        audio_intent=_optional_str(data.get("audio_intent")),
        motion=_optional_asset_from_dict(data.get("motion"), "motion"),
        music=_optional_asset_from_dict(data.get("music"), "music"),
        sfx=_optional_asset_from_dict(data.get("sfx"), "sfx"),
        sfx_start_clip_id=_optional_str(data.get("sfx_start_clip_id")),
        sfx_end_clip_id=_optional_str(data.get("sfx_end_clip_id")),
        metadata=_mapping(data.get("metadata")),
    )


def _music_arc_from_dict(data: Any) -> MusicArcPlan:
    if not isinstance(data, dict):
        raise ValueError("each music arc must be an object")
    duck_under_voiceover = data.get("duck_under_voiceover")
    return MusicArcPlan(
        id=_required_str(data, "id"),
        output=_required_str(data, "output"),
        prompt=_required_str(data, "prompt"),
        start_scene_id=_required_str(data, "start_scene_id"),
        end_scene_id=_required_str(data, "end_scene_id"),
        purpose=_optional_str(data.get("purpose")),
        duck_under_voiceover=bool(duck_under_voiceover) if duck_under_voiceover is not None else True,
        provider=_optional_str(data.get("provider")),
        model=_optional_str(data.get("model")),
        mix=_optional_mix_from_dict(data.get("mix")),
    )


def _sfx_cue_from_dict(data: Any) -> SfxCuePlan:
    if not isinstance(data, dict):
        raise ValueError("each sfx cue must be an object")
    return SfxCuePlan(
        id=_required_str(data, "id"),
        output=_required_str(data, "output"),
        prompt=_required_str(data, "prompt"),
        start_clip_id=_required_str(data, "start_clip_id"),
        end_clip_id=_optional_str(data.get("end_clip_id")),
        prompt_influence=_optional_float(data.get("prompt_influence")),
        provider=_optional_str(data.get("provider")),
        model=_optional_str(data.get("model")),
        mix=_optional_mix_from_dict(data.get("mix")),
    )


def _ambience_cue_from_dict(data: Any) -> AmbienceCuePlan:
    if not isinstance(data, dict):
        raise ValueError("each ambience cue must be an object")
    return AmbienceCuePlan(
        id=_required_str(data, "id"),
        output=_required_str(data, "output"),
        prompt=_required_str(data, "prompt"),
        start_scene_id=_required_str(data, "start_scene_id"),
        end_scene_id=_optional_str(data.get("end_scene_id")),
        starts_before_scene_sec=max(0.0, _optional_float(data.get("starts_before_scene_sec")) or 0.0),
        ends_after_scene_sec=max(0.0, _optional_float(data.get("ends_after_scene_sec")) or 0.0),
        provider=_optional_str(data.get("provider")),
        model=_optional_str(data.get("model")),
        mix=_optional_mix_from_dict(data.get("mix")),
    )


def _visual_clip_from_dict(data: Any) -> PlannedVisualClip:
    if not isinstance(data, dict):
        raise ValueError("each visual clip must be an object")
    clip_type = _required_str(data, "type")
    asset_kind: AssetKind = "motion" if clip_type == "motion" else "video" if clip_type == "video" else "still"
    asset = _asset_from_dict(data.get("asset"), asset_kind)
    source_asset = _optional_asset_from_dict(data.get("source_asset"), "still")
    return PlannedVisualClip(
        id=_optional_str(data.get("id")) or _optional_str(data.get("clip_id")) or _clip_id_from_output(asset.output),
        type=clip_type,
        asset=asset,
        source_asset=source_asset,
        duration=_optional_str(data.get("duration")),
        anchor=_optional_str(data.get("anchor")),
        ken_burns=_optional_str(data.get("ken_burns")),
        fit=_optional_str(data.get("fit")),
        shot_type=_optional_str(data.get("shot_type")),
        edit=_mapping_or_none(data.get("edit")),
        camera=_mapping_or_none(data.get("camera")),
        grade=_mapping_or_none(data.get("grade")),
        source_path=_optional_str(data.get("source_path")),
        media_candidate_id=_optional_str(data.get("media_candidate_id")),
        media_source_id=_optional_str(data.get("media_source_id")),
        media_usage=_optional_str(data.get("media_usage")),
        media_attribution=_optional_str(data.get("media_attribution")),
        ideal_media_type=_optional_str(data.get("ideal_media_type")),
        selection_reason=_optional_str(data.get("selection_reason")),
        fallback_media_type=_optional_str(data.get("fallback_media_type")),
        cost_priority=_optional_str(data.get("cost_priority")),
    )


def _optional_asset_from_dict(data: Any, kind: AssetKind) -> PlannedAsset | None:
    if data is None:
        return None
    return _asset_from_dict(data, kind)


def _asset_from_dict(data: Any, expected_kind: AssetKind) -> PlannedAsset:
    if not isinstance(data, dict):
        raise ValueError(f"{expected_kind} asset must be an object")
    kind = data.get("kind", expected_kind)
    if kind != expected_kind:
        raise ValueError(f"expected {expected_kind} asset, got {kind!r}")
    return PlannedAsset(
        kind=expected_kind,
        output=_required_str(data, "output"),
        prompt=_optional_str(data.get("prompt")),
        text=_optional_str(data.get("text")),
        tts_text=_optional_str(data.get("tts_text") or data.get("voiceover_tts")),
        voiceover_direction=_optional_str(data.get("voiceover_direction")),
        source=_optional_str(data.get("source")),
        duration=_optional_str(data.get("duration")),
        provider=_optional_str(data.get("provider")),
        model=_optional_str(data.get("model")),
        mix=_optional_mix_from_dict(data.get("mix")),
    )


def _clip_id_from_output(output: str) -> str:
    stem = Path(output).stem.strip()
    return stem or "clip"


def _required_str(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"plan JSON must contain non-empty {key!r}")
    return value.strip()


def _optional_str(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _optional_mix_from_dict(data: Any) -> AudioMixPlan | None:
    if not isinstance(data, dict):
        return None
    role = _optional_str(data.get("role"))
    base_gain_db = _optional_float(data.get("base_gain_db"))
    if role is None or base_gain_db is None:
        return None
    duck_under_voiceover = data.get("duck_under_voiceover")
    return AudioMixPlan(
        role=role,
        base_gain_db=base_gain_db,
        duck_under_voiceover=bool(duck_under_voiceover) if duck_under_voiceover is not None else True,
        ducked_gain_db=_optional_float(data.get("ducked_gain_db")),
        fade_in_sec=max(0.0, _optional_float(data.get("fade_in_sec")) or 0.0),
        fade_out_sec=max(0.0, _optional_float(data.get("fade_out_sec")) or 0.0),
        priority=_optional_str(data.get("priority")) or "background",
    )


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _mapping_or_none(value: Any) -> dict[str, Any] | None:
    return value if isinstance(value, dict) else None


def _list_of_dicts(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _string_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return tuple(part.strip() for part in value.split(",") if part.strip())
    if isinstance(value, list):
        return tuple(item.strip() for item in value if isinstance(item, str) and item.strip())
    return ()


def _drop_none(value):
    if isinstance(value, dict):
        return {k: _drop_none(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_drop_none(item) for item in value if item is not None]
    if isinstance(value, tuple):
        return [_drop_none(item) for item in value if item is not None]
    return value
