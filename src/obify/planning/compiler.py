from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from obify.core.settings import AudioMixLoudnessFloorSettings
from obify.core.manifest import ManifestModel
from obify.planning.models import PlannedAsset, ProductionPlan, load_plan_json


class ManifestCompileError(ValueError):
    pass


def compile_plan_file(
    plan_path: Path,
    output_path: Path,
    *,
    audio_mix_floors: AudioMixLoudnessFloorSettings | None = None,
) -> ManifestModel:
    plan = load_plan_json(plan_path)
    return write_manifest_from_plan(
        plan,
        output_path,
        audio_mix_floors=audio_mix_floors,
    )


def write_manifest_from_plan(
    plan: ProductionPlan,
    output_path: Path,
    *,
    provenance: dict[str, Any] | None = None,
    audio_mix_floors: AudioMixLoudnessFloorSettings | None = None,
) -> ManifestModel:
    manifest = manifest_from_plan(
        plan,
        provenance=provenance,
        audio_mix_floors=audio_mix_floors,
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    data = _manifest_dump_for_write(manifest)
    output_path.write_text(
        yaml.safe_dump(
            data,
            sort_keys=False,
            allow_unicode=True,
            width=120,
        ),
        encoding="utf-8",
    )
    return manifest


def _manifest_dump_for_write(manifest: ManifestModel) -> dict[str, Any]:
    data = manifest.model_dump(mode="json", exclude_none=True)
    _strip_generated_audio_duration_fields(data)
    _prefer_motion_video_duration_key(data)
    return data


def _strip_generated_audio_duration_fields(data: dict[str, Any]) -> None:
    generation = data.get("generation")
    if isinstance(generation, dict):
        defaults = generation.get("defaults")
        if isinstance(defaults, dict):
            for key in ("music", "sfx"):
                values = defaults.get(key)
                if isinstance(values, dict):
                    values.pop("duration_sec", None)

    audio = data.get("audio")
    if not isinstance(audio, dict):
        return
    for key in ("music", "sound_effects", "ambience"):
        cues = audio.get(key)
        if not isinstance(cues, list):
            continue
        for cue in cues:
            if not isinstance(cue, dict):
                continue
            cue.pop("duration_sec", None)
            generation = cue.get("generation")
            if isinstance(generation, dict):
                generation.pop("duration_sec", None)


def _prefer_motion_video_duration_key(data: dict[str, Any]) -> None:
    generation = data.get("generation")
    if isinstance(generation, dict):
        defaults = generation.get("defaults")
        if isinstance(defaults, dict):
            for key in ("motion", "video"):
                values = defaults.get(key)
                if isinstance(values, dict) and "duration_sec" in values:
                    values["duration"] = values.pop("duration_sec")

    scenes = data.get("scenes")
    if not isinstance(scenes, list):
        return
    for scene in scenes:
        if not isinstance(scene, dict):
            continue
        visual = scene.get("visual")
        if isinstance(visual, dict):
            _prefer_visual_duration_key(visual)
        visuals = scene.get("visuals")
        if isinstance(visuals, list):
            for item in visuals:
                if isinstance(item, dict):
                    _prefer_visual_duration_key(item)


def _prefer_visual_duration_key(visual: dict[str, Any]) -> None:
    if visual.get("type") not in {"motion", "video", "generated_motion", "generated_video"}:
        return
    if "duration_sec" in visual:
        visual["duration"] = visual.pop("duration_sec")


def manifest_from_plan(
    plan: ProductionPlan,
    *,
    provenance: dict[str, Any] | None = None,
    audio_mix_floors: AudioMixLoudnessFloorSettings | None = None,
) -> ManifestModel:
    data = manifest_dict_from_plan(
        plan,
        provenance=provenance,
        audio_mix_floors=audio_mix_floors,
    )
    return ManifestModel.model_validate(data)


def manifest_dict_from_plan(
    plan: ProductionPlan,
    *,
    provenance: dict[str, Any] | None = None,
    audio_mix_floors: AudioMixLoudnessFloorSettings | None = None,
) -> dict[str, Any]:
    audio_mix_floors = audio_mix_floors or AudioMixLoudnessFloorSettings()
    defaults = plan.defaults
    output = _output_defaults(defaults)
    generation = _generation_defaults(defaults)
    scenes: list[dict[str, Any]] = []
    music: list[dict[str, Any]] = []
    sound_effects: list[dict[str, Any]] = []
    ambience: list[dict[str, Any]] = []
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
                    _music_manifest(
                        scene,
                        scene.music,
                        audio_mix_floors=audio_mix_floors,
                    ),
                    reusable_audio,
                    asset_type="music",
                )
            )
        if scene.sfx:
            sound_effects.append(
                _reuse_audio_path(
                    _sfx_manifest(
                        scene,
                        scene.sfx,
                        audio_mix_floors=audio_mix_floors,
                    ),
                    reusable_audio,
                    asset_type="sfx",
                )
            )
        if duration_sec is not None:
            cursor_sec = round(cursor_sec + duration_sec, 2)
    for arc in plan.music_arcs:
        music.append(
            _reuse_audio_path(
                _music_arc_manifest(
                    arc,
                    scene_windows,
                    audio_mix_floors=audio_mix_floors,
                ),
                reusable_audio,
                asset_type="music",
            )
        )
    for cue in plan.sfx_cues:
        sound_effects.append(
            _reuse_audio_path(
                _sfx_cue_manifest(cue, audio_mix_floors=audio_mix_floors),
                reusable_audio,
                asset_type="sfx",
            )
        )
    for cue in plan.ambience_cues:
        ambience.append(
            _reuse_audio_path(
                _ambience_cue_manifest(
                    cue,
                    scene_windows,
                    audio_mix_floors=audio_mix_floors,
                ),
                reusable_audio,
                asset_type="ambience",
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
    if music or sound_effects or ambience:
        data["audio"] = {}
        if music:
            data["audio"]["music"] = music
        if sound_effects:
            data["audio"]["sound_effects"] = sound_effects
        if ambience:
            data["audio"]["ambience"] = ambience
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
    presentation = _scene_presentation(scene)
    if presentation:
        data["presentation"] = presentation
    title_card = _scene_title_card(scene.title)
    if title_card:
        data["title_card"] = title_card
    if duration_sec is not None:
        data["duration_sec"] = duration_sec
    if scene.voiceover:
        data["voiceover"] = {
            "type": "generated",
            "output": scene.voiceover.output,
            "generation": _generation_spec(
                scene.voiceover,
                text=scene.voiceover.text,
                tts_text=scene.voiceover.tts_text,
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
    if scene.still and scene.still.prompt:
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
            "duration": duration_sec,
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
            "duration_sec": duration_sec,
            **({"ken_burns": scene.visual_ken_burns} if scene.visual_ken_burns else {}),
            **({"fit": scene.visual_fit} if scene.visual_fit else {}),
        }
        if scene.transition_in:
            data["transition_in"] = scene.transition_in
        return data
    raise ManifestCompileError(f"scene {scene.id!r} needs a visual or motion asset")


def _scene_presentation(scene) -> dict[str, Any] | None:
    metadata = scene.metadata if isinstance(getattr(scene, "metadata", None), dict) else {}
    raw = metadata.get("presentation")
    values = raw if isinstance(raw, dict) else metadata
    result = _drop_none(
        {
            "profile": _optional_string(values.get("profile") or values.get("presentation_profile")),
            "headline": _optional_string(values.get("headline") or values.get("presentation_headline")),
            "supporting_line": _optional_string(
                values.get("supporting_line") or values.get("presentation_supporting_line")
            ),
            "highlight": _optional_string(values.get("highlight") or values.get("presentation_highlight")),
            "highlight_kind": _optional_string(values.get("highlight_kind")),
            "highlight_anchor": _optional_string(values.get("highlight_anchor")),
        }
    )
    return result or None


def _scene_title_card(value: str | None) -> str | None:
    if not value:
        return None
    title = _strip_presentation_prefix(" ".join(value.split()))
    if not title:
        return None
    lowered = title.lower()
    if re.fullmatch(r"scene\s+\d+", lowered):
        return None
    return title[:92].rstrip()


def _strip_presentation_prefix(value: str) -> str:
    title = value.strip(" ,:;-")
    for _ in range(2):
        lowered = title.lower()
        replaced = False
        for prefix in (
            "news brief",
            "the headline",
            "headline",
            "visual montage",
            "fact check",
            "latest",
            "source",
            "verified update",
            "update",
            "chapter",
            "act",
        ):
            if lowered == prefix:
                return ""
            if lowered.startswith(prefix + ":"):
                title = title[len(prefix) + 1 :].strip(" ,:;-")
                replaced = True
                break
            if lowered.startswith(prefix + " - "):
                title = title[len(prefix) + 3 :].strip(" ,:;-")
                replaced = True
                break
        if not replaced:
            break
    return title


def _optional_string(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _music_manifest(
    scene,
    asset: PlannedAsset,
    *,
    audio_mix_floors: AudioMixLoudnessFloorSettings,
) -> dict[str, Any]:
    return {
        "path": asset.output,
        "role": "bed",
        "start_scene_id": scene.id,
        "loop": True,
        "mix": _mix_manifest(
            asset.mix or _default_music_mix(scene.audio_intent),
            asset_type="music",
            audio_mix_floors=audio_mix_floors,
        ),
        "generation": _generation_spec(asset, prompt=asset.prompt),
    }


def _visual_clip_manifest(scene, clip) -> dict[str, Any]:
    if clip.source_path:
        duration_key = "duration" if clip.type in {"motion", "video"} else "duration_sec"
        return _drop_none(
            {
                "id": clip.id,
                "type": clip.type,
                "path": clip.source_path,
                "ken_burns": clip.ken_burns if clip.type == "still" else None,
                "fit": clip.fit,
                "anchor": clip.anchor,
                duration_key: parse_duration_hint(clip.duration) if clip.duration else None,
                "shot_type": clip.shot_type,
                "edit": clip.edit,
                "camera": clip.camera,
                "grade": clip.grade,
            }
        )
    if clip.type == "video":
        return _drop_none(
            {
                "id": clip.id,
                "type": "generated_video",
                "source": clip.source_asset.output if clip.source_asset else None,
                "output": clip.asset.output,
                "generation": _generation_spec(
                    clip.asset,
                    prompt=clip.asset.prompt,
                ),
                "source_generation": (
                    _generation_spec(
                        clip.source_asset,
                        prompt=clip.source_asset.prompt,
                    )
                    if clip.source_asset
                    else None
                ),
                "characters": list(scene.characters) if clip.source_asset else None,
                "fit": clip.fit,
                "anchor": clip.anchor,
                "duration": parse_duration_hint(clip.duration) if clip.duration else None,
                "shot_type": clip.shot_type,
                "edit": clip.edit,
                "camera": clip.camera,
                "grade": clip.grade,
            }
        )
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
                "duration_sec": parse_duration_hint(clip.duration) if clip.duration else None,
                "shot_type": clip.shot_type,
                "edit": clip.edit,
                "camera": clip.camera,
                "grade": clip.grade,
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
                "duration": parse_duration_hint(clip.duration) if clip.duration else None,
                "shot_type": clip.shot_type,
                "edit": clip.edit,
                "camera": clip.camera,
                "grade": clip.grade,
            }
        )
    raise ManifestCompileError(
        f"scene {scene.id!r} uses unsupported visual clip type {clip.type!r}"
    )


def _sfx_manifest(
    scene,
    asset: PlannedAsset,
    *,
    audio_mix_floors: AudioMixLoudnessFloorSettings,
) -> dict[str, Any]:
    start_clip_id = scene.sfx_start_clip_id or _scene_first_clip_id(scene)
    end_clip_id = scene.sfx_end_clip_id or start_clip_id
    return {
        "path": asset.output,
        "start_clip_id": start_clip_id,
        **({"end_clip_id": end_clip_id} if end_clip_id != start_clip_id else {}),
        "mix": _mix_manifest(
            asset.mix or _default_sfx_mix(scene.audio_intent),
            asset_type="sfx",
            audio_mix_floors=audio_mix_floors,
        ),
        "generation": _generation_spec(asset, prompt=asset.prompt),
    }


def _sfx_cue_manifest(
    cue,
    *,
    audio_mix_floors: AudioMixLoudnessFloorSettings,
) -> dict[str, Any]:
    end_clip_id = cue.end_clip_id or cue.start_clip_id
    return _drop_none(
        {
            "path": cue.output,
            "start_clip_id": cue.start_clip_id,
            "end_clip_id": end_clip_id if end_clip_id != cue.start_clip_id else None,
            "prompt_influence": cue.prompt_influence,
            "mix": _mix_manifest(
                cue.mix or _default_sfx_mix(None),
                asset_type="sfx",
                audio_mix_floors=audio_mix_floors,
            ),
            "generation": {
                "provider": cue.provider,
                "model": cue.model,
                "prompt": cue.prompt,
            },
        }
    )


def _ambience_cue_manifest(
    cue,
    scene_windows: dict[str, tuple[float, float | None]],
    *,
    audio_mix_floors: AudioMixLoudnessFloorSettings,
) -> dict[str, Any]:
    start_scene_id = _resolve_scene_reference(cue.start_scene_id, scene_windows)
    end_scene_id = _resolve_scene_reference(cue.end_scene_id or cue.start_scene_id, scene_windows)
    if start_scene_id is None:
        raise ManifestCompileError(
            f"ambience cue {cue.id!r} references unknown start scene {cue.start_scene_id!r}"
        )
    if end_scene_id is None:
        raise ManifestCompileError(
            f"ambience cue {cue.id!r} references unknown end scene {cue.end_scene_id!r}"
        )
    return _drop_none(
        {
            "path": cue.output,
            "start_scene_id": start_scene_id,
            "end_scene_id": end_scene_id if end_scene_id != start_scene_id else None,
            "starts_before_scene_sec": cue.starts_before_scene_sec,
            "ends_after_scene_sec": cue.ends_after_scene_sec,
            "loop": True,
            "mix": _mix_manifest(
                cue.mix or _default_ambience_mix(),
                asset_type="ambience",
                audio_mix_floors=audio_mix_floors,
            ),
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
    *,
    audio_mix_floors: AudioMixLoudnessFloorSettings,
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
        "mix": _mix_manifest(
            arc.mix or _default_music_mix(None, duck_under_voiceover=arc.duck_under_voiceover),
            asset_type="music",
            audio_mix_floors=audio_mix_floors,
        ),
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
    tts_text: str | None = None,
    voiceover_direction: str | None = None,
    duration_sec: float | None = None,
) -> dict[str, Any]:
    return _drop_none({
        "provider": asset.provider,
        "model": asset.model,
        "prompt": prompt,
        "text": text,
        "tts_text": tts_text,
        "voiceover_direction": voiceover_direction,
        "duration_sec": duration_sec,
    })


def _mix_manifest(
    mix,
    *,
    asset_type: str,
    audio_mix_floors: AudioMixLoudnessFloorSettings,
) -> dict[str, Any]:
    base_gain_db, ducked_gain_db = _compensated_mix_levels(
        mix,
        asset_type=asset_type,
        audio_mix_floors=audio_mix_floors,
    )
    return _drop_none(
        {
            "role": mix.role,
            "base_gain_db": base_gain_db,
            "duck_under_voiceover": mix.duck_under_voiceover,
            "ducked_gain_db": ducked_gain_db,
            "fade_in_sec": mix.fade_in_sec,
            "fade_out_sec": mix.fade_out_sec,
            "priority": mix.priority,
        }
    )


def _compensated_mix_levels(
    mix,
    *,
    asset_type: str,
    audio_mix_floors: AudioMixLoudnessFloorSettings,
) -> tuple[float, float | None]:
    base_floor, duck_floor = _mix_loudness_floor(
        mix,
        asset_type=asset_type,
        audio_mix_floors=audio_mix_floors,
    )
    base_gain_db = max(float(mix.base_gain_db), base_floor)
    ducked_gain_db = mix.ducked_gain_db
    if mix.duck_under_voiceover and ducked_gain_db is not None:
        ducked_gain_db = max(float(ducked_gain_db), duck_floor)
    return base_gain_db, ducked_gain_db


def _mix_loudness_floor(
    mix,
    *,
    asset_type: str,
    audio_mix_floors: AudioMixLoudnessFloorSettings,
) -> tuple[float, float]:
    if asset_type == "music":
        floor = audio_mix_floors.music
        return floor.base_gain_db, floor.ducked_gain_db
    if asset_type == "ambience":
        floor = audio_mix_floors.ambience
        return floor.base_gain_db, floor.ducked_gain_db
    role = str(getattr(mix, "role", "") or "").strip().lower()
    priority = str(getattr(mix, "priority", "") or "").strip().lower()
    if priority == "foreground" or role in {"foreground", "transition", "hit"}:
        floor = audio_mix_floors.sfx_foreground
        return floor.base_gain_db, floor.ducked_gain_db
    floor = audio_mix_floors.sfx_background
    return floor.base_gain_db, floor.ducked_gain_db


def _default_music_mix(audio_intent: str | None, *, duck_under_voiceover: bool | None = None):
    from obify.planning.models import AudioMixPlan

    intent = (audio_intent or "voiceover_led").strip().lower()
    if duck_under_voiceover is None:
        duck_under_voiceover = intent not in {"music_only", "ambient_only", "silence"}
    if not duck_under_voiceover:
        return AudioMixPlan(
            role="score",
            base_gain_db=-3.0,
            duck_under_voiceover=False,
            ducked_gain_db=None,
            fade_in_sec=1.5,
            fade_out_sec=2.0,
            priority="foreground",
        )
    if intent == "mixed":
        base_gain_db, ducked_gain_db = -6.0, -20.0
    else:
        base_gain_db, ducked_gain_db = -8.0, -22.0
    return AudioMixPlan(
        role="score",
        base_gain_db=base_gain_db,
        duck_under_voiceover=True,
        ducked_gain_db=ducked_gain_db,
        fade_in_sec=1.5,
        fade_out_sec=2.0,
        priority="background",
    )


def _default_sfx_mix(audio_intent: str | None):
    from obify.planning.models import AudioMixPlan

    intent = (audio_intent or "voiceover_led").strip().lower()
    if intent in {"music_only", "ambient_only"}:
        return AudioMixPlan(
            role="ambient",
            base_gain_db=-10.0,
            duck_under_voiceover=False,
            fade_in_sec=0.5,
            fade_out_sec=1.0,
            priority="foreground" if intent == "ambient_only" else "background",
        )
    if intent == "mixed":
        return AudioMixPlan(
            role="foley",
            base_gain_db=-8.0,
            duck_under_voiceover=True,
            ducked_gain_db=-18.0,
            fade_in_sec=0.2,
            fade_out_sec=0.5,
            priority="foreground",
        )
    return AudioMixPlan(
        role="ambient",
        base_gain_db=-12.0,
        duck_under_voiceover=True,
        ducked_gain_db=-26.0,
        fade_in_sec=0.5,
        fade_out_sec=1.0,
        priority="background",
    )


def _default_ambience_mix():
    from obify.planning.models import AudioMixPlan

    return AudioMixPlan(
        role="ambient",
        base_gain_db=-18.0,
        duck_under_voiceover=True,
        ducked_gain_db=-28.0,
        fade_in_sec=1.0,
        fade_out_sec=1.5,
        priority="background",
    )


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
            for key in (
                "transition_dur_sec",
                "style",
                "ken_burns_quality",
                "default_ken_burns",
                "render_quality",
            )
            if key in output
        },
    }


def _generation_defaults(defaults: dict[str, Any]) -> dict[str, Any]:
    generation = defaults.get("generation") if isinstance(defaults, dict) else None
    if not isinstance(generation, dict):
        return {}
    generation = _drop_none(generation)
    generation_defaults = generation.get("defaults")
    if isinstance(generation_defaults, dict):
        for key in ("motion", "video"):
            values = generation_defaults.get(key)
            if isinstance(values, dict) and "duration_sec" in values:
                values["duration"] = values.pop("duration_sec")
    return generation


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
