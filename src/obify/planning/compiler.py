from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from obify.core.manifest import ManifestModel
from obify.planning.models import PlannedAsset, ProductionPlan, load_plan_json


class ManifestCompileError(ValueError):
    pass


def compile_plan_file(plan_path: Path, output_path: Path) -> ManifestModel:
    plan = load_plan_json(plan_path)
    return write_manifest_from_plan(plan, output_path)


def write_manifest_from_plan(
    plan: ProductionPlan,
    output_path: Path,
    *,
    provenance: dict[str, Any] | None = None,
) -> ManifestModel:
    manifest = manifest_from_plan(plan, provenance=provenance)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        yaml.safe_dump(
            manifest.model_dump(mode="json", exclude_none=True),
            sort_keys=False,
            allow_unicode=True,
            width=120,
        ),
        encoding="utf-8",
    )
    return manifest


def manifest_from_plan(
    plan: ProductionPlan,
    *,
    provenance: dict[str, Any] | None = None,
) -> ManifestModel:
    data = manifest_dict_from_plan(plan, provenance=provenance)
    return ManifestModel.model_validate(data)


def manifest_dict_from_plan(
    plan: ProductionPlan,
    *,
    provenance: dict[str, Any] | None = None,
) -> dict[str, Any]:
    defaults = plan.defaults
    output = _output_defaults(defaults)
    generation = _generation_defaults(defaults)
    scenes: list[dict[str, Any]] = []
    music: list[dict[str, Any]] = []
    sound_effects: list[dict[str, Any]] = []
    reusable_audio: dict[tuple[Any, ...], str] = {}
    cursor_sec = 0.0
    scene_windows: dict[str, tuple[float, float | None]] = {}

    for scene in plan.scenes:
        duration_sec = parse_duration_hint(scene.duration)
        scene_windows[scene.id] = (cursor_sec, duration_sec)
        scenes.append(_scene_manifest(scene, duration_sec))
        if scene.music:
            music.append(
                _reuse_audio_path(
                    _music_manifest(scene.id, scene.music, cursor_sec, duration_sec),
                    reusable_audio,
                    asset_type="music",
                )
            )
        if scene.sfx:
            sound_effects.append(
                _reuse_audio_path(
                    _sfx_manifest(scene, scene.sfx),
                    reusable_audio,
                    asset_type="sfx",
                )
            )
        if duration_sec is not None:
            cursor_sec = round(cursor_sec + duration_sec, 2)
    for arc in plan.music_arcs:
        music.append(
            _reuse_audio_path(
                _music_arc_manifest(arc, scene_windows),
                reusable_audio,
                asset_type="music",
            )
        )
    for cue in plan.sfx_cues:
        sound_effects.append(
            _reuse_audio_path(
                _sfx_cue_manifest(cue),
                reusable_audio,
                asset_type="sfx",
            )
        )

    data: dict[str, Any] = {
        "version": 1,
        "title": plan.title,
        "slug": plan.slug,
        "output": output,
        "scenes": scenes,
    }
    if provenance:
        data["provenance"] = provenance
    if generation:
        data["generation"] = generation
    if music or sound_effects:
        data["audio"] = {}
        if music:
            data["audio"]["music"] = music
        if sound_effects:
            data["audio"]["sound_effects"] = sound_effects
    return data


def parse_duration_hint(value: str | None) -> float | None:
    if value is None:
        return None
    text = value.strip().lower()
    if not text:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return _positive_duration(float(text), value)
    timestamp_match = re.fullmatch(r"(?:(\d+):)?([0-5]?\d):([0-5]\d)", text)
    if timestamp_match:
        hours_text, minutes_text, seconds_text = timestamp_match.groups()
        total = int(seconds_text) + int(minutes_text) * 60
        if hours_text is not None:
            total += int(hours_text) * 3600
        return _positive_duration(float(total), value)

    total = 0.0
    matched = False
    for match in re.finditer(r"(\d+(?:\.\d+)?)\s*(h|hr|hrs|hour|hours|m|min|mins|minute|minutes|s|sec|secs|second|seconds)", text):
        matched = True
        amount = float(match.group(1))
        unit = match.group(2)
        if unit.startswith("h"):
            total += amount * 3600
        elif unit.startswith("m"):
            total += amount * 60
        else:
            total += amount
    if matched:
        return _positive_duration(round(total, 2), value)
    raise ManifestCompileError(f"unsupported duration hint: {value!r}")


def _scene_manifest(scene, duration_sec: float | None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": scene.id,
    }
    if scene.voiceover:
        data["voiceover"] = {
            "type": "generated",
            "output": scene.voiceover.output,
            "generation": _generation_spec(
                scene.voiceover,
                text=scene.voiceover.text,
                voiceover_direction=scene.voiceover.voiceover_direction,
            ),
        }
    if scene.characters:
        data["characters"] = list(scene.characters)
    if scene.visual_clips:
        if scene.transition_in:
            data["transition_in"] = scene.transition_in
        data["visuals"] = [
            _visual_clip_manifest(scene, clip)
            for clip in scene.visual_clips
        ]
        return data
    if scene.still:
        data["still"] = {
            "type": "generated",
            "output": scene.still.output,
            "characters": list(scene.characters),
            "generation": _generation_spec(scene.still, prompt=scene.still.prompt),
        }
    if scene.motion:
        source = scene.motion.source or (scene.still.output if scene.still else None)
        if not source:
            raise ManifestCompileError(
                f"scene {scene.id!r} has generated motion but no still/source asset"
            )
        data["visual"] = {
            "id": _default_clip_id(scene.id),
            "type": "generated_motion",
            "source": source,
            "output": scene.motion.output,
            "generation": _generation_spec(
                scene.motion,
                prompt=scene.motion.prompt,
            ),
        }
        if scene.transition_in:
            data["transition_in"] = scene.transition_in
        return data
    if scene.still:
        data["visual"] = {
            "id": _default_clip_id(scene.id),
            "type": "still",
            "path": scene.still.output,
            **({"ken_burns": scene.visual_ken_burns} if scene.visual_ken_burns else {}),
            **({"fit": scene.visual_fit} if scene.visual_fit else {}),
        }
        if scene.transition_in:
            data["transition_in"] = scene.transition_in
        return data
    raise ManifestCompileError(f"scene {scene.id!r} needs a visual or motion asset")


def _music_manifest(
    scene_id: str,
    asset: PlannedAsset,
    start_sec: float,
    duration_sec: float | None,
) -> dict[str, Any]:
    return {
        "path": asset.output,
        "role": "bed",
        "start_scene_id": scene_id,
        "loop": True,
        "generation": _generation_spec(asset, prompt=asset.prompt),
    }


def _visual_clip_manifest(scene, clip) -> dict[str, Any]:
    if clip.type == "still":
        return _drop_none(
            {
                "id": clip.id,
                "type": "generated_still",
                "output": clip.asset.output,
                "characters": list(scene.characters),
                "generation": _generation_spec(
                    clip.asset,
                    prompt=clip.asset.prompt,
                ),
                "ken_burns": clip.ken_burns,
                "fit": clip.fit,
                "anchor": clip.anchor,
            }
        )
    if clip.type == "motion":
        if clip.source_asset is None or not clip.source_asset.prompt:
            raise ManifestCompileError(
                f"scene {scene.id!r} motion clip is missing a source still asset"
            )
        return _drop_none(
            {
                "id": clip.id,
                "type": "generated_motion",
                "source": clip.source_asset.output,
                "output": clip.asset.output,
                "generation": _generation_spec(
                    clip.asset,
                    prompt=clip.asset.prompt,
                ),
                "source_generation": _generation_spec(
                    clip.source_asset,
                    prompt=clip.source_asset.prompt,
                ),
                "fit": clip.fit,
                "characters": list(scene.characters),
                "anchor": clip.anchor,
            }
        )
    raise ManifestCompileError(
        f"scene {scene.id!r} uses unsupported visual clip type {clip.type!r}"
    )


def _sfx_manifest(
    scene,
    asset: PlannedAsset,
) -> dict[str, Any]:
    start_clip_id = scene.sfx_start_clip_id or _scene_first_clip_id(scene)
    end_clip_id = scene.sfx_end_clip_id or start_clip_id
    return {
        "path": asset.output,
        "start_clip_id": start_clip_id,
        **({"end_clip_id": end_clip_id} if end_clip_id != start_clip_id else {}),
        "generation": _generation_spec(asset, prompt=asset.prompt),
    }


def _sfx_cue_manifest(cue) -> dict[str, Any]:
    end_clip_id = cue.end_clip_id or cue.start_clip_id
    return _drop_none(
        {
            "path": cue.output,
            "start_clip_id": cue.start_clip_id,
            "end_clip_id": end_clip_id if end_clip_id != cue.start_clip_id else None,
            "prompt_influence": cue.prompt_influence,
            "generation": {
                "provider": cue.provider,
                "model": cue.model,
                "prompt": cue.prompt,
            },
        }
    )


def _scene_first_clip_id(scene) -> str:
    if scene.visual_clips:
        return scene.visual_clips[0].id
    return _default_clip_id(scene.id)


def _default_clip_id(scene_id: str) -> str:
    return f"{scene_id}_clip_01"


def _music_arc_manifest(
    arc,
    scene_windows: dict[str, tuple[float, float | None]],
) -> dict[str, Any]:
    start_scene_id = _resolve_scene_reference(arc.start_scene_id, scene_windows)
    end_scene_id = _resolve_scene_reference(arc.end_scene_id, scene_windows)
    if start_scene_id is None:
        raise ManifestCompileError(
            f"music arc {arc.id!r} references unknown start scene {arc.start_scene_id!r}"
        )
    if end_scene_id is None:
        raise ManifestCompileError(
            f"music arc {arc.id!r} references unknown end scene {arc.end_scene_id!r}"
        )
    scene_ids = list(scene_windows.keys())
    start_index = scene_ids.index(start_scene_id)
    end_index = scene_ids.index(end_scene_id)
    if end_index < start_index:
        raise ManifestCompileError(
            f"music arc {arc.id!r} ends before it starts: {arc.start_scene_id!r} -> {arc.end_scene_id!r}"
        )
    return {
        "path": arc.output,
        "role": "bed",
        "start_scene_id": start_scene_id,
        **({"end_scene_id": end_scene_id} if end_scene_id != start_scene_id else {}),
        "loop": True,
        "generation": _drop_none(
            {
                "provider": arc.provider,
                "model": arc.model,
                "prompt": arc.prompt,
            }
        ),
    }


def _resolve_scene_reference(
    scene_id: str,
    scene_windows: dict[str, tuple[float, float | None]],
) -> str | None:
    if scene_id in scene_windows:
        return scene_id
    normalized = _scene_reference_key(scene_id)
    matches = [
        candidate
        for candidate in scene_windows
        if _scene_reference_key(candidate) == normalized
    ]
    if len(matches) == 1:
        return matches[0]
    return None


def _scene_reference_key(scene_id: str) -> str:
    return scene_id.strip().lower().replace("-", "_")


def _reuse_audio_path(
    cue: dict[str, Any],
    reusable_audio: dict[tuple[Any, ...], str],
    *,
    asset_type: str,
) -> dict[str, Any]:
    signature = _audio_reuse_signature(asset_type, cue)
    if signature is None:
        return cue
    existing = reusable_audio.get(signature)
    if existing is None:
        reusable_audio[signature] = cue["path"]
        return cue
    return {**cue, "path": existing}


def _audio_reuse_signature(asset_type: str, cue: dict[str, Any]) -> tuple[Any, ...] | None:
    generation = cue.get("generation")
    if not isinstance(generation, dict):
        return None
    prompt = _normalized_text(generation.get("prompt") or generation.get("text"))
    if not prompt:
        return None
    return (
        asset_type,
        _normalized_text(generation.get("provider")),
        _normalized_text(generation.get("model")),
        _normalized_text(generation.get("preset")),
        prompt,
        _duration_key(generation.get("duration_sec") or cue.get("duration_sec")),
    )


def _generation_spec(
    asset: PlannedAsset,
    *,
    prompt: str | None = None,
    text: str | None = None,
    voiceover_direction: str | None = None,
    duration_sec: float | None = None,
) -> dict[str, Any]:
    return _drop_none({
        "provider": asset.provider,
        "model": asset.model,
        "prompt": prompt,
        "text": text,
        "voiceover_direction": voiceover_direction,
        "duration_sec": duration_sec,
    })


def _output_defaults(defaults: dict[str, Any]) -> dict[str, Any]:
    output = defaults.get("output") if isinstance(defaults, dict) else {}
    output = output if isinstance(output, dict) else {}
    return {
        "resolution": output.get("resolution", "1920x1080"),
        "framerate": output.get("framerate", 30),
        "format": output.get("format", "mp4"),
        "codec": output.get("codec", "h264"),
        **{
            key: output[key]
            for key in ("transition_dur_sec", "style", "ken_burns_quality", "default_ken_burns")
            if key in output
        },
    }


def _generation_defaults(defaults: dict[str, Any]) -> dict[str, Any]:
    generation = defaults.get("generation") if isinstance(defaults, dict) else None
    if not isinstance(generation, dict):
        return {}
    return _drop_none(generation)


def _positive_duration(value: float, original: str) -> float:
    if value <= 0:
        raise ManifestCompileError(f"duration must be greater than zero: {original!r}")
    return value


def _normalized_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = " ".join(value.strip().lower().split())
    return normalized or None


def _duration_key(value: Any) -> float | None:
    try:
        return round(float(value), 3)
    except (TypeError, ValueError):
        return None


def _drop_none(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _drop_none(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_drop_none(item) for item in value if item is not None]
    return value
