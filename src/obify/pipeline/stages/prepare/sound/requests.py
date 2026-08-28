from __future__ import annotations

from typing import Any

from obify.domain import AssetRequest
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.prepare.sound.director import (
    agent_metadata,
    float_or_default,
    list_of_dicts,
    moment_start_sec,
    scene_by_id,
)
from obify.pipeline.stages.prepare.sound.prompts import (
    SFX_PROMPT_MAX_CHARS,
    default_ambience_prompt,
    default_music_prompt,
    default_sfx_prompt,
    fit_provider_text,
    instrumental_music_prompt,
)


def requests_from_sound_design(
    *, state: PipelineState, design: dict[str, Any], include_music: bool, include_sfx: bool
) -> list[AssetRequest]:
    requests: list[AssetRequest] = []
    if include_music:
        for index, bed in enumerate(music_beds_for_requests(design, state=state), start=1):
            requests.append(music_request(state=state, bed=bed, index=index, design=design))
    if include_sfx:
        for index, bed in enumerate(list_of_dicts(design.get("ambience_beds")), start=1):
            requests.append(ambience_request(bed=bed, index=index, state=state, design=design))
        for index, moment in enumerate(list_of_dicts(design.get("sfx_moments")), start=1):
            requests.append(sfx_request(moment=moment, index=index, state=state, design=design))
    return requests


def music_beds_for_requests(
    design: dict[str, Any], *, state: PipelineState
) -> tuple[dict[str, Any], ...]:
    beds = list(list_of_dicts(design.get("music_beds")))
    if len(beds) <= 1:
        return tuple(beds)
    timing = state.require_timing()
    filtered: list[dict[str, Any]] = []
    full_timeline_seen = False
    for bed in beds:
        start_sec = float_or_default(bed.get("start_sec"), default=0.0)
        end_sec = float_or_default(bed.get("end_sec"), default=timing.duration_sec)
        is_full_timeline = abs(start_sec) <= 0.01 and abs(end_sec - timing.duration_sec) <= 0.01
        if is_full_timeline and full_timeline_seen:
            continue
        if is_full_timeline:
            full_timeline_seen = True
        filtered.append(bed)
    return tuple(filtered)


def music_request(*, state: PipelineState, bed: dict[str, Any], index: int, design: dict[str, Any]) -> AssetRequest:
    episode = state.require_episode()
    start_sec = float_or_default(bed.get("start_sec"), default=0.0)
    end_sec = float_or_default(bed.get("end_sec"), default=state.require_timing().duration_sec)
    duration_sec = max(0.5, end_sec - start_sec)
    raw_prompt = bed.get("prompt") or default_music_prompt(title=episode.title, tone=episode.tone)
    prompt = instrumental_music_prompt(str(raw_prompt))
    mood = str(bed["mood"]).strip() if bed.get("mood") is not None else None
    return AssetRequest(
        request_id=f"sound-music-{index:03d}", kind="music", prompt=prompt,
        duration_sec=duration_sec,
        style_tags=tuple(tag for tag in ("music", "score", mood, episode.tone or "") if tag),
        required=bed.get("required") if isinstance(bed.get("required"), bool) else True,
        metadata={
            "stage": "sound", "scope": "episode", "audio_role": "music_bed",
            "source": design.get("source"), "start_sec": start_sec, "end_sec": end_sec,
            "duck_under_voiceover": bed.get("duck_under_voiceover") if isinstance(bed.get("duck_under_voiceover"), bool) else True,
            "target_lufs": float_or_default(bed.get("target_lufs"), default=-24.0), "mood": mood,
            "music_policy": "instrumental_only", "disallow_vocals": True,
            "mix_notes": dict(design.get("mix_notes") or {}), **agent_metadata(design),
            **_editorial_metadata(bed),
        },
    )


def ambience_request(*, bed: dict[str, Any], index: int, state: PipelineState, design: dict[str, Any]) -> AssetRequest:
    scene = scene_by_id(state, str(bed.get("scene_id")).strip() if bed.get("scene_id") is not None else None)
    has_timeline_bounds = bed.get("start_sec") is not None and bed.get("end_sec") is not None
    start_sec = float_or_default(bed.get("start_sec"), default=scene_start(scene) if scene else 0.0)
    end_sec = float_or_default(
        bed.get("end_sec"), default=scene_end(scene) if scene else start_sec + 5.0
    )
    if end_sec <= start_sec:
        end_sec = start_sec + 0.5
    raw_prompt = str(bed.get("prompt") or default_ambience_prompt(scene))
    prompt = fit_provider_text(raw_prompt)
    return AssetRequest(
        request_id=f"sound-ambience-{index:03d}", kind="sfx",
        scene_id=scene.scene_id if scene else (str(bed.get("scene_id")).strip() if bed.get("scene_id") is not None else None),
        prompt=prompt, duration_sec=max(0.5, end_sec - start_sec),
        style_tags=tuple(tag for tag in ("sfx", "ambience", scene.role if scene else None, bed.get("mood")) if tag),
        required=bed.get("required") if isinstance(bed.get("required"), bool) else False,
        metadata={
            "stage": "sound", "scope": "scene", "audio_role": "ambience_bed", "source": design.get("source"),
            "scene_role": scene.role if scene else None, "start_sec": start_sec, "end_sec": end_sec,
            "duck_under_voiceover": bed.get("duck_under_voiceover") if isinstance(bed.get("duck_under_voiceover"), bool) else True,
            "target_lufs": float_or_default(bed.get("target_lufs"), default=-30.0),
            "prompt_original_char_count": len(raw_prompt), "prompt_max_char_count": SFX_PROMPT_MAX_CHARS,
            "prompt_truncated": len(prompt) < len(raw_prompt), "mix_notes": dict(design.get("mix_notes") or {}),
            "placement_source": "sound_timeline" if has_timeline_bounds else "scene_timing",
            **agent_metadata(design),
            **_editorial_metadata(bed),
        },
    )


def sfx_request(*, moment: dict[str, Any], index: int, state: PipelineState, design: dict[str, Any]) -> AssetRequest:
    scene = scene_by_id(state, str(moment.get("scene_id")).strip() if moment.get("scene_id") is not None else None)
    explicit_start = moment.get("start_sec")
    explicit_end = moment.get("end_sec")
    has_timeline_bounds = explicit_start is not None and explicit_end is not None
    start_sec = float_or_default(explicit_start, default=0.0)
    duration_sec = float_or_default(moment.get("duration_sec"), default=1.2)
    if has_timeline_bounds:
        duration_sec = max(0.2, float_or_default(explicit_end, default=start_sec + duration_sec) - start_sec)
    else:
        start_sec = moment_start_sec(moment, scene=scene, duration_sec=duration_sec)
    end_sec = start_sec + max(0.2, duration_sec)
    raw_prompt = str(moment.get("prompt") or default_sfx_prompt(scene))
    prompt = fit_provider_text(raw_prompt)
    return AssetRequest(
        request_id=f"sound-sfx-{index:03d}", kind="sfx",
        scene_id=scene.scene_id if scene else (str(moment.get("scene_id")).strip() if moment.get("scene_id") is not None else None),
        prompt=prompt, duration_sec=max(0.2, duration_sec),
        style_tags=tuple(tag for tag in ("sfx", "moment", moment.get("mood")) if tag),
        required=moment.get("required") if isinstance(moment.get("required"), bool) else False,
        metadata={
            "stage": "sound", "scope": "moment", "audio_role": "sfx_moment",
            "mix_priority": str(moment.get("mix_priority") or "accent"),
            "moment_intent": str(moment.get("intent") or moment.get("mood") or "story_punctuation"),
            "source": design.get("source"), "scene_role": scene.role if scene else None,
            "start_sec": round(start_sec, 3), "end_sec": round(end_sec, 3),
            "time_hint": moment.get("time_hint"), "anchor_text": moment.get("anchor_text"),
            "placement_source": "sound_timeline" if has_timeline_bounds else "derived_time_hint",
            "duck_under_voiceover": moment.get("duck_under_voiceover") if isinstance(moment.get("duck_under_voiceover"), bool) else False,
            "target_lufs": float_or_default(moment.get("target_lufs"), default=-19.0),
            "standout_policy": "short_editorial_accent_above_music_below_voiceover",
            "prompt_original_char_count": len(raw_prompt), "prompt_max_char_count": SFX_PROMPT_MAX_CHARS,
            "prompt_truncated": len(prompt) < len(raw_prompt), "mix_notes": dict(design.get("mix_notes") or {}),
            **agent_metadata(design),
            **_editorial_metadata(moment),
        },
    )


def scene_start(scene: Any) -> float:
    return float_or_default(scene.metadata.get("start_sec"), default=0.0)


def scene_end(scene: Any) -> float:
    default = scene_start(scene) + max(0.5, float(scene.actual_duration_sec or 0.5))
    return float_or_default(scene.metadata.get("end_sec"), default=default)


def _editorial_metadata(item: dict[str, Any]) -> dict[str, Any]:
    return {
        key: item[key]
        for key in ("sound_cue_id", "playback_mode", "story_purpose")
        if item.get(key) is not None
    }
