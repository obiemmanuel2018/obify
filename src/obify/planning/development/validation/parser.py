from __future__ import annotations

import json
from typing import Any

from obify.core.settings import PlanningSettings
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


def agent_response_text(response: Any) -> str:
    if isinstance(response, dict):
        structured = response.get("structured_response")
        if structured is not None:
            if hasattr(structured, "model_dump_json"):
                return structured.model_dump_json()
            if hasattr(structured, "json"):
                return structured.json()
            if isinstance(structured, dict):
                return json.dumps(structured, ensure_ascii=False)
        if isinstance(response.get("output"), str):
            return response["output"]
        messages = response.get("messages")
        if isinstance(messages, list) and messages:
            return message_content(messages[-1])
    return message_content(response)


def message_content(response: Any) -> str:
    content = getattr(response, "content", response)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(parts)
    return str(content)


def developed_script_from_json(
    payload: str,
    *,
    request: StoryDevelopmentRequest,
    settings: PlanningSettings,
) -> DevelopedScript:
    data = json_object(payload)
    scenes_raw = data.get("scenes")
    if not isinstance(scenes_raw, list) or not scenes_raw:
        raise ValueError("script development JSON must include non-empty scenes")
    title = string(data.get("title")) or request.title or request.path.stem.replace("-", " ").title()
    frontmatter = data.get("frontmatter") if isinstance(data.get("frontmatter"), dict) else {}
    merged_frontmatter: dict[str, Any] = {
        **request.frontmatter,
        **frontmatter,
        "title": title,
        "source": request.path.name,
        "development_stage": "draft",
        "development_method": "intelligent",
        "development_provider": settings.provider,
        "development_model": settings.model_for_stage(""),
        "generated_by": settings.model,
    }
    scenes: list[DevelopedScene] = []
    for index, item in enumerate(scenes_raw, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"scene {index} must be an object")
        scenes.append(
            DevelopedScene(
                id=string(item.get("id")) or f"scene_{index:02d}",
                title=string(item.get("title")) or f"Scene {index:02d}",
                voiceover=string(item.get("voiceover")),
                audio_intent=string(item.get("audio_intent")),
                voiceover_tts=string(item.get("voiceover_tts")) or string(item.get("tts_text")),
                voiceover_direction=string(item.get("voiceover_direction")),
                estimated_voiceover_duration=string(item.get("estimated_voiceover_duration")),
                voice_profile=string(item.get("voice_profile")),
                timing_risk=string(item.get("timing_risk")),
                visual=string(item.get("visual")),
                visual_clips=visual_clips(item.get("visual_clips")),
                visual_ken_burns=string(item.get("visual_ken_burns")) or string(item.get("ken_burns")),
                visual_fit=string(item.get("visual_fit")) or string(item.get("fit")),
                transition_in=string(item.get("transition_in")),
                motion=string(item.get("motion")),
                music=string(item.get("music")),
                music_mix=audio_mix(item.get("music_mix")),
                sfx=string(item.get("sfx")),
                sfx_mix=audio_mix(item.get("sfx_mix")),
                sfx_start_clip_id=string(item.get("sfx_start_clip_id")) or string(item.get("sfx_start_clip")),
                sfx_end_clip_id=string(item.get("sfx_end_clip_id")) or string(item.get("sfx_end_clip")),
                characters=string_tuple(item.get("characters")),
                duration=string(item.get("duration")),
                notes=string(item.get("notes")),
                metadata=mapping(item.get("metadata")),
                production_priority=production_priority(item.get("production_priority")),
            )
        )
    notes = string_tuple(data.get("notes"))
    if not notes:
        notes = ("Review scene pacing, character locks, music, and SFX before generation.",)
    return DevelopedScript(
        title=title,
        scenes=tuple(scenes),
        frontmatter=merged_frontmatter,
        notes=notes,
        development_brief=mapping(data.get("development_brief")),
        creative_treatment=mapping(data.get("creative_treatment")),
        characters=character_designs(data.get("characters")),
        music_arcs=music_arcs(data.get("music_arcs")),
        sfx_cues=sfx_cues(data.get("sfx_cues")),
        ambience_cues=ambience_cues(data.get("ambience_cues") or data.get("ambience")),
        quality_check=mapping(data.get("quality_check")),
    )


def json_object(payload: str) -> dict[str, Any]:
    text = extract_json_object_text(payload)
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("script development JSON must be an object")
    return data


def extract_json_object_text(payload: str) -> str:
    text = payload.strip()
    if text.startswith("```"):
        text = text.removeprefix("```json").removeprefix("```").strip()
        text = text.removesuffix("```").strip()
    if text.startswith("{"):
        return text

    start = text.find("{")
    if start < 0:
        return text

    depth = 0
    in_string = False
    escaped = False
    for index, char in enumerate(text[start:], start=start):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[start : index + 1]

    return text[start:]


def required_string(item: dict[str, Any], key: str, index: int) -> str:
    value = string(item.get(key))
    if not value:
        raise ValueError(f"scene {index} missing {key}")
    return value


def string(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def string_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return tuple(part.strip() for part in value.split(",") if part.strip())
    if isinstance(value, list):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return (str(value).strip(),) if str(value).strip() else ()


def mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def character_designs(value: Any) -> tuple[CharacterDesign, ...]:
    if not isinstance(value, list):
        return ()
    designs: list[CharacterDesign] = []
    for index, item in enumerate(value, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"character {index} must be an object")
        character_id = string(item.get("id"))
        if not character_id:
            raise ValueError(f"character {index} missing id")
        visual_traits = item.get("visual_traits")
        if visual_traits is None:
            visual_traits = {}
        if not isinstance(visual_traits, dict):
            raise ValueError(f"character {character_id!r} visual_traits must be an object")
        lock_strength = string(item.get("lock_strength")) or "high"
        if lock_strength not in {"low", "medium", "high"}:
            raise ValueError(f"character {character_id!r} lock_strength must be low, medium, or high")
        designs.append(
            CharacterDesign(
                id=character_id,
                name=string(item.get("name")),
                description=string(item.get("description")),
                prompt=string(item.get("prompt")) or string(item.get("reference_prompt")),
                visual_traits=visual_traits,
                lock_strength=lock_strength,
            )
        )
    return tuple(designs)


def music_arcs(value: Any) -> tuple[MusicArc, ...]:
    if not isinstance(value, list):
        return ()
    arcs: list[MusicArc] = []
    for index, item in enumerate(value, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"music arc {index} must be an object")
        arc_id = string(item.get("id")) or f"music-arc-{index:02d}"
        prompt = string(item.get("prompt"))
        start_scene_id = string(item.get("start_scene_id")) or string(item.get("start_scene"))
        end_scene_id = string(item.get("end_scene_id")) or string(item.get("end_scene"))
        if not prompt:
            raise ValueError(f"music arc {arc_id!r} missing prompt")
        if not start_scene_id:
            raise ValueError(f"music arc {arc_id!r} missing start_scene_id")
        if not end_scene_id:
            raise ValueError(f"music arc {arc_id!r} missing end_scene_id")
        duck_under_voiceover = item.get("duck_under_voiceover")
        arcs.append(
            MusicArc(
                id=arc_id,
                prompt=prompt,
                start_scene_id=start_scene_id,
                end_scene_id=end_scene_id,
                purpose=string(item.get("purpose")),
                duck_under_voiceover=(
                    bool(duck_under_voiceover)
                    if duck_under_voiceover is not None
                    else True
                ),
                mix=audio_mix(item.get("mix")),
            )
        )
    return tuple(arcs)


def sfx_cues(value: Any) -> tuple[SfxCue, ...]:
    if not isinstance(value, list):
        return ()
    cues: list[SfxCue] = []
    for index, item in enumerate(value, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"sfx cue {index} must be an object")
        cue_id = string(item.get("id")) or f"sfx-{index:02d}"
        prompt = string(item.get("prompt"))
        start_clip_id = string(item.get("start_clip_id")) or string(item.get("start_clip"))
        if not prompt:
            raise ValueError(f"sfx cue {cue_id!r} missing prompt")
        if not start_clip_id:
            raise ValueError(f"sfx cue {cue_id!r} missing start_clip_id")
        cues.append(
            SfxCue(
                id=cue_id,
                prompt=prompt,
                start_clip_id=start_clip_id,
                end_clip_id=string(item.get("end_clip_id")) or string(item.get("end_clip")),
                mix=audio_mix(item.get("mix")),
            )
        )
    return tuple(cues)


def ambience_cues(value: Any) -> tuple[AmbienceCue, ...]:
    if not isinstance(value, list):
        return ()
    cues: list[AmbienceCue] = []
    for index, item in enumerate(value, start=1):
        if not isinstance(item, dict):
            raise ValueError(f"ambience cue {index} must be an object")
        cue_id = string(item.get("id")) or f"ambience-{index:02d}"
        prompt = string(item.get("prompt"))
        start_scene_id = string(item.get("start_scene_id")) or string(item.get("scene_id"))
        if not prompt:
            raise ValueError(f"ambience cue {cue_id!r} missing prompt")
        if not start_scene_id:
            raise ValueError(f"ambience cue {cue_id!r} missing start_scene_id")
        cues.append(
            AmbienceCue(
                id=cue_id,
                prompt=prompt,
                start_scene_id=start_scene_id,
                end_scene_id=string(item.get("end_scene_id")) or string(item.get("end_scene")),
                starts_before_scene_sec=max(0.0, float_or_zero(item.get("starts_before_scene_sec"))),
                ends_after_scene_sec=max(0.0, float_or_zero(item.get("ends_after_scene_sec"))),
                mix=audio_mix(item.get("mix")),
            )
        )
    return tuple(cues)


def visual_clips(value: Any) -> tuple[VisualClip, ...]:
    if isinstance(value, list):
        clips: list[VisualClip] = []
        for index, item in enumerate(value, start=1):
            if not isinstance(item, dict):
                raise ValueError(f"visual clip {index} must be an object")
            prompt = string(item.get("prompt"))
            if not prompt:
                raise ValueError(f"visual clip {index} missing prompt")
            clip_type = string(item.get("type")) or "still"
            clips.append(
                VisualClip(
                    type=clip_type,
                    prompt=prompt,
                    id=string(item.get("id")) or string(item.get("clip_id")),
                    motion=string(item.get("motion")),
                    duration=string(item.get("duration")),
                    anchor=string(item.get("anchor")),
                    ken_burns=string(item.get("ken_burns")),
                    fit=string(item.get("fit")),
                    shot_type=string(item.get("shot_type")),
                    edit=mapping_or_none(item.get("edit")),
                    camera=mapping_or_none(item.get("camera")),
                    grade=mapping_or_none(item.get("grade")),
                    priority=string(item.get("priority")),
                    media_preference=string(item.get("media_preference")),
                    ideal_media_type=string(item.get("ideal_media_type")),
                    selection_reason=string(item.get("selection_reason")),
                    fallback_media_type=string(item.get("fallback_media_type")),
                    cost_priority=string(item.get("cost_priority")),
                    movement_reason=string(item.get("movement_reason")),
                    notes=string(item.get("notes")),
                    source_path=string(item.get("source_path")),
                    media_candidate_id=string(item.get("media_candidate_id")),
                    media_source_id=string(item.get("media_source_id")),
                    media_usage=string(item.get("media_usage")),
                    media_attribution=string(item.get("media_attribution")),
                )
            )
        return tuple(clips)
    return ()


def mapping_or_none(value: Any) -> dict[str, Any] | None:
    return value if isinstance(value, dict) and value else None


def production_priority(value: Any) -> ProductionPriority:
    if not isinstance(value, dict):
        return ProductionPriority()
    return ProductionPriority(
        motion=int_between(value.get("motion"), minimum=0, maximum=10),
        video=int_between(value.get("video"), minimum=0, maximum=10),
        music=int_between(value.get("music"), minimum=0, maximum=10),
        sfx=int_between(value.get("sfx"), minimum=0, maximum=10),
        reason=string(value.get("reason")),
    )


def audio_mix(value: Any) -> AudioMix | None:
    if not isinstance(value, dict):
        return None
    role = string(value.get("role"))
    base_gain_db = optional_float(value.get("base_gain_db"))
    if role is None or base_gain_db is None:
        return None
    duck_under_voiceover = value.get("duck_under_voiceover")
    return AudioMix(
        role=role,
        base_gain_db=base_gain_db,
        duck_under_voiceover=bool(duck_under_voiceover) if duck_under_voiceover is not None else True,
        ducked_gain_db=optional_float(value.get("ducked_gain_db")),
        fade_in_sec=max(0.0, optional_float(value.get("fade_in_sec")) or 0.0),
        fade_out_sec=max(0.0, optional_float(value.get("fade_out_sec")) or 0.0),
        priority=string(value.get("priority")) or "background",
    )


def optional_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def float_or_zero(value: Any) -> float:
    return optional_float(value) or 0.0


def int_between(value: Any, *, minimum: int, maximum: int) -> int:
    if value is None:
        return 0
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return 0
    return max(minimum, min(maximum, parsed))
