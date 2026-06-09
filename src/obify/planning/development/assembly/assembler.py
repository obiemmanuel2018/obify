from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

from obify.core.models import KEN_BURNS_VARIANTS
from obify.editorial.profiles import resolve_character_policy
from obify.planning.development.models import (
    AudioMix,
    AmbienceCue,
    CharacterDesign,
    DevelopedScene,
    DevelopedScript,
    MusicArc,
    SfxCue,
    VisualClip,
    ProductionPriority,
)
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult, artifact_data

_TRANSITIONS = {"cut", "fade", "dissolve", "wipe_left", "wipe_right", "slide_left", "slide_right"}
_STILL_FITS = {"cover", "contain"}
_MOTION_FITS = {"loop", "trim", "stretch"}
_SHOT_TYPES = {"establishing", "medium", "closeup", "insert", "reaction", "detail", "final_hold"}
_EDIT_EMPHASIS = {"low", "medium", "high"}
_CUT_STYLES = {"normal", "hard", "soft", "delayed", "audio_first", "picture_first"}
_CAMERA_MOVES = {
    "slow_push", "pull_back", "pan", "drift", "locked", "settle",
    "orbit", "dolly_zoom", "rack_focus",
}
_CAMERA_INTENSITIES = {"subtle", "normal", "dramatic"}
_CAMERA_ANCHORS = {"center", "face_left_third", "object_right", "horizon"}
_GRADE_TEMPERATURES = {"neutral", "warm", "cool"}
_GRADE_CONTRASTS = {"soft", "normal", "strong"}
_GRADE_SATURATIONS = {"restrained", "normal", "rich"}
_GRADE_VIGNETTES = {"none", "subtle", "strong"}
_GRADE_GRAINS = {"none", "fine", "visible"}


def assemble_developed_script(context: DevelopmentChainContext) -> DevelopedScript:
    request = context.request
    producer_data = artifact_data(context, "producer")
    title = _production_title(request, producer_data)
    scene_rows = _list(artifact_data(context, "scene_writer").get("scenes"))
    visuals = _by_scene(_list(artifact_data(context, "visual_director").get("visuals")))
    sfx_items = _list(artifact_data(context, "sound_music_designer").get("sfx"))
    ambience_items = _list(artifact_data(context, "sound_music_designer").get("ambience"))
    sfx = _by_sfx_scene(sfx_items)
    character_policy = resolve_character_policy(request)
    include_characters = character_policy != "disabled"
    raw_characters = (
        ()
        if not include_characters
        else tuple(
            _character(item)
            for item in _list(artifact_data(context, "visual_director").get("characters"))
            if _string(item.get("id")) and _is_reference_subject(item)
        )
    )
    character_aliases = _character_aliases(raw_characters)
    scenes = tuple(
        _developed_scene(
            index,
            row,
            visuals,
            sfx,
            character_aliases,
            include_characters=include_characters,
            content_mode=request.content_mode,
        )
        for index, row in enumerate(scene_rows, start=1)
    )
    music_arcs = tuple(
        _music_arc(index, item)
        for index, item in enumerate(_list(artifact_data(context, "sound_music_designer").get("music_arcs")), start=1)
    )
    sfx_cues = tuple(_sfx_cue(index, item) for index, item in enumerate(sfx_items, start=1))
    ambience_cues = tuple(
        _ambience_cue(index, item)
        for index, item in enumerate(ambience_items, start=1)
    )
    music_arcs = _repair_music_arc_scene_refs(music_arcs, scenes)
    sfx_cues = _repair_sfx_cue_clip_refs(sfx_cues, scenes)
    ambience_cues = _repair_ambience_scene_refs(ambience_cues, scenes)
    frontmatter = {
        "title": title,
        "source": request.path.name,
        "development_stage": "assembled",
        "development_method": "role_agent_pipeline",
    }
    channel_announcement = _channel_announcement(artifact_data(context, "scene_writer"))
    if channel_announcement:
        frontmatter["channel_announcement"] = channel_announcement
    for key, value in (
        ("content_mode", request.content_mode),
        ("format_profile", request.format_profile),
        ("target_duration", request.target_duration),
        ("tone", request.tone),
        ("visual_style", request.visual_style),
        ("audience", request.audience),
        ("reporting_cutoff", request.reporting_cutoff),
    ):
        if value:
            frontmatter[key] = value
    if request.constraints:
        frontmatter["constraints"] = list(request.constraints)
    scene_provenance = {
        scene.id: scene.metadata
        for scene in scenes
        if scene.metadata
    }
    if scene_provenance:
        frontmatter["scene_provenance"] = scene_provenance
    characters = _dedupe_characters(raw_characters)
    characters = _with_missing_characters(characters, scenes)
    return DevelopedScript(
        title=title,
        scenes=scenes,
        frontmatter=frontmatter,
        notes=("Assembled from role-agent development artifacts.",),
        development_brief=_development_brief(context),
        creative_treatment=_creative_treatment(context),
        characters=characters,
        music_arcs=music_arcs,
        sfx_cues=sfx_cues,
        ambience_cues=ambience_cues,
    )


def _channel_announcement(scene_writer_data: dict[str, Any]) -> dict[str, str] | None:
    raw = scene_writer_data.get("channel_announcement")
    if not isinstance(raw, dict):
        return None
    voiceover = _clean(raw.get("voiceover"))
    if not voiceover:
        return None
    return {"voiceover": voiceover}


def _developed_scene(
    index: int,
    row: dict[str, Any],
    visuals_by_scene: dict[str, dict[str, Any]],
    sfx_by_scene: dict[str, dict[str, Any]],
    character_aliases: dict[str, str],
    *,
    include_characters: bool = True,
    content_mode: str | None = None,
) -> DevelopedScene:
    scene_id = _script_scene_ref(_string(row.get("id")) or f"scene_{index:02d}")
    visual = visuals_by_scene.get(scene_id, {})
    clips = _visual_clips(visual, content_mode=content_mode)
    return DevelopedScene(
        id=scene_id,
        title=_scene_title(row.get("title"), index),
        voiceover=_clean(row.get("voiceover")),
        voiceover_tts=_clean(row.get("voiceover_tts")) or _clean(row.get("tts_text")),
        voiceover_direction=_clean(row.get("voiceover_direction")),
        visual=None if clips else _scene_visual_fallback(visual, row),
        visual_clips=clips,
        transition_in=_transition(_clean(visual.get("transition_in"))),
        sfx=_clean(sfx_by_scene.get(scene_id, {}).get("prompt")),
        sfx_start_clip_id=_canonical_clip_id(_clean(sfx_by_scene.get(scene_id, {}).get("start_clip_id"))),
        sfx_end_clip_id=_canonical_clip_id(_clean(sfx_by_scene.get(scene_id, {}).get("end_clip_id"))),
        characters=(
            tuple(_normalize_scene_characters(_string_list(row.get("characters")), character_aliases))
            if include_characters
            else ()
        ),
        duration=_clean(row.get("duration_target")),
        metadata=_scene_metadata(row),
        production_priority=_production_priority(row.get("production_priority")),
    )


def _scene_title(value: Any, index: int) -> str:
    title = _clean(value)
    if not title:
        return f"Scene {index:02d}"
    title = _strip_presentation_prefix(title)
    if not title:
        return f"Scene {index:02d}"
    return title[:92].rstrip(" ,:;-")


def _strip_presentation_prefix(value: str) -> str:
    title = " ".join(value.split()).strip(" ,:;-")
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


def _scene_metadata(row: dict[str, Any]) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    for key in ("source_beat_id", "source_anchor"):
        value = _clean(row.get(key))
        if value:
            metadata[key] = value
    presentation = _presentation_metadata(row)
    if presentation:
        metadata["presentation"] = presentation
    for key in ("claim_ids", "source_ids", "quote_ids"):
        values = _string_list(row.get(key))
        if values:
            metadata[key] = values
    return metadata


def _presentation_metadata(row: dict[str, Any]) -> dict[str, Any]:
    values = {
        "profile": _clean(row.get("presentation_profile") or row.get("profile")),
        "headline": _clean(row.get("presentation_headline") or row.get("headline")),
        "supporting_line": _clean(row.get("supporting_line") or row.get("presentation_supporting_line")),
        "highlight": _clean(row.get("highlight") or row.get("presentation_highlight")),
        "highlight_kind": _clean(row.get("highlight_kind")),
        "highlight_anchor": _clean(row.get("highlight_anchor")),
    }
    return {key: value for key, value in values.items() if value}


def _visual_clips(visual: dict[str, Any], *, content_mode: str | None = None) -> tuple[VisualClip, ...]:
    clips = []
    for index, item in enumerate(_list(visual.get("clips")), start=1):
        clip_type = _clip_type(_clean(item.get("type")))
        source_path = _clean(item.get("source_path"))
        clips.append(
            VisualClip(
                type=clip_type,
                prompt=_clean(item.get("prompt")) or "",
                id=_clean(item.get("id")) or _clean(item.get("clip_id")),
                motion=_clean(item.get("motion")),
                duration=_clean(item.get("duration")),
                anchor=_clean(item.get("anchor_text")) or _clean(item.get("anchor")),
                ken_burns=_ken_burns(_clean(item.get("ken_burns"))),
                fit=_fit(_clean(item.get("fit")), clip_type),
                shot_type=_shot_type(_clean(item.get("shot_type"))),
                edit=_edit(item.get("edit")),
                camera=_camera(item.get("camera")),
                grade=_grade(item.get("grade")),
                priority=_clean(item.get("priority")),
                selection_reason=_clean(item.get("selection_reason")),
                fallback_media_type=_clean(item.get("fallback_media_type")),
                cost_priority=_clean(item.get("cost_priority")),
                notes=_clean(item.get("visual_intent")),
                source_path=source_path,
                media_candidate_id=_clean(item.get("media_candidate_id")),
                media_source_id=_clean(item.get("media_source_id")),
                media_usage=_media_usage(
                    _clean(item.get("media_usage")),
                    source_path=source_path,
                    content_mode=content_mode,
                ),
                media_attribution=_clean(item.get("media_attribution")),
            )
        )
    return tuple(clip for clip in clips if clip.prompt)


def _media_usage(value: str | None, *, source_path: str | None, content_mode: str | None) -> str | None:
    if value:
        return value
    if content_mode != "news":
        return None
    return "publishable" if source_path else "illustrative_generation"


def _music_arc(index: int, item: dict[str, Any]) -> MusicArc:
    start_scene_id = _string(item.get("start_scene_id"))
    end_scene_id = _string(item.get("end_scene_id"))
    return MusicArc(
        id=_string(item.get("id")) or f"music-arc-{index:02d}",
        prompt=_string(item.get("prompt")) or "Quiet cinematic bed.",
        start_scene_id=_script_scene_ref(start_scene_id) if start_scene_id else start_scene_id,
        end_scene_id=_script_scene_ref(end_scene_id) if end_scene_id else end_scene_id,
        purpose=_clean(item.get("purpose")),
        duck_under_voiceover=bool(item.get("duck_under_voiceover", True)),
        mix=_audio_mix(item.get("mix")),
    )


def _sfx_cue(index: int, item: dict[str, Any]) -> SfxCue:
    start_clip_id = _string(item.get("start_clip_id"))
    if not start_clip_id and _string(item.get("scene_id")):
        start_clip_id = f"{_script_scene_ref(_string(item.get('scene_id')))}_clip_01"
    end_clip_id = _clean(item.get("end_clip_id"))
    return SfxCue(
        id=_string(item.get("id")) or f"sfx-{index:02d}",
        prompt=_string(item.get("prompt")) or "Subtle cinematic sound effect.",
        start_clip_id=_canonical_clip_id(start_clip_id),
        end_clip_id=_canonical_clip_id(end_clip_id) if end_clip_id else None,
        mix=_audio_mix(item.get("mix")),
    )


def _ambience_cue(index: int, item: dict[str, Any]) -> AmbienceCue:
    start_scene_id = _string(item.get("start_scene_id")) or _string(item.get("scene_id"))
    end_scene_id = _string(item.get("end_scene_id"))
    return AmbienceCue(
        id=_string(item.get("id")) or f"ambience-{index:02d}",
        prompt=_string(item.get("prompt")) or "Restrained location ambience under narration.",
        start_scene_id=_script_scene_ref(start_scene_id) if start_scene_id else f"scene_{index:02d}",
        end_scene_id=_script_scene_ref(end_scene_id) if end_scene_id else None,
        starts_before_scene_sec=max(0.0, _float(item.get("starts_before_scene_sec")) or 0.0),
        ends_after_scene_sec=max(0.0, _float(item.get("ends_after_scene_sec")) or 0.0),
        mix=_audio_mix(item.get("mix")),
    )


def _repair_music_arc_scene_refs(
    arcs: tuple[MusicArc, ...],
    scenes: tuple[DevelopedScene, ...],
) -> tuple[MusicArc, ...]:
    aliases = _scene_ref_aliases(scenes)
    return tuple(
        replace(
            arc,
            start_scene_id=aliases.get(arc.start_scene_id, arc.start_scene_id),
            end_scene_id=aliases.get(arc.end_scene_id, arc.end_scene_id),
        )
        for arc in arcs
    )


def _repair_ambience_scene_refs(
    cues: tuple[AmbienceCue, ...],
    scenes: tuple[DevelopedScene, ...],
) -> tuple[AmbienceCue, ...]:
    aliases = _scene_ref_aliases(scenes)
    return tuple(
        replace(
            cue,
            start_scene_id=aliases.get(cue.start_scene_id, cue.start_scene_id),
            end_scene_id=(
                aliases.get(cue.end_scene_id, cue.end_scene_id)
                if cue.end_scene_id is not None
                else None
            ),
        )
        for cue in cues
    )


def _repair_sfx_cue_clip_refs(
    cues: tuple[SfxCue, ...],
    scenes: tuple[DevelopedScene, ...],
) -> tuple[SfxCue, ...]:
    aliases = _clip_ref_aliases(scenes)
    return tuple(
        replace(
            cue,
            start_clip_id=aliases.get(cue.start_clip_id, cue.start_clip_id),
            end_clip_id=(
                aliases.get(cue.end_clip_id, cue.end_clip_id)
                if cue.end_clip_id is not None
                else None
            ),
        )
        for cue in cues
    )


def _scene_ref_aliases(scenes: tuple[DevelopedScene, ...]) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for index, scene in enumerate(scenes, start=1):
        for alias in _numeric_scene_aliases(index):
            aliases[alias] = scene.id
    return aliases


def _clip_ref_aliases(scenes: tuple[DevelopedScene, ...]) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for scene_index, scene in enumerate(scenes, start=1):
        clip_count = max(1, len(scene.visual_clips))
        for clip_index in range(1, clip_count + 1):
            actual = _actual_clip_id(scene, clip_index)
            for scene_alias in _numeric_scene_aliases(scene_index):
                aliases[f"{scene_alias}_clip_{clip_index:02d}"] = actual
                aliases[f"{scene_alias}_clip_{clip_index}"] = actual
                aliases[f"{scene_alias}-clip-{clip_index:02d}"] = actual
                aliases[f"{scene_alias}-clip-{clip_index}"] = actual
    return aliases


def _actual_clip_id(scene: DevelopedScene, clip_index: int) -> str:
    if scene.visual_clips and clip_index <= len(scene.visual_clips):
        clip = scene.visual_clips[clip_index - 1]
        if clip.id:
            return clip.id
    return f"{scene.id}_clip_{clip_index:02d}"


def _numeric_scene_aliases(index: int) -> tuple[str, ...]:
    return (
        f"scene_{index:02d}",
        f"scene_{index}",
        f"scene-{index:02d}",
        f"scene-{index}",
    )


def _audio_mix(value: Any) -> AudioMix | None:
    if not isinstance(value, dict):
        return None
    role = _clean(value.get("role"))
    base_gain_db = _float(value.get("base_gain_db"))
    if role is None or base_gain_db is None:
        return None
    duck_under_voiceover = value.get("duck_under_voiceover")
    return AudioMix(
        role=role,
        base_gain_db=base_gain_db,
        duck_under_voiceover=bool(duck_under_voiceover) if duck_under_voiceover is not None else True,
        ducked_gain_db=_float(value.get("ducked_gain_db")),
        fade_in_sec=max(0.0, _float(value.get("fade_in_sec")) or 0.0),
        fade_out_sec=max(0.0, _float(value.get("fade_out_sec")) or 0.0),
        priority=_clean(value.get("priority")) or "background",
    )


def _production_priority(value: Any) -> ProductionPriority:
    if not isinstance(value, dict):
        return ProductionPriority()
    return ProductionPriority(
        motion=_int_between(value.get("motion"), minimum=0, maximum=10),
        video=_int_between(value.get("video"), minimum=0, maximum=10),
        music=_int_between(value.get("music"), minimum=0, maximum=10),
        sfx=_int_between(value.get("sfx"), minimum=0, maximum=10),
        reason=_clean(value.get("reason")),
    )


def _int_between(value: Any, *, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return minimum
    return min(max(parsed, minimum), maximum)


def _float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _character(item: dict[str, Any]) -> CharacterDesign:
    character_id = _canonical_character_id(_string(item.get("id")) or _string(item.get("name")))
    return CharacterDesign(
        id=character_id,
        name=_clean(item.get("name")),
        description=_clean(item.get("description")),
        prompt=_clean(item.get("prompt")),
        visual_traits=item.get("visual_traits") if isinstance(item.get("visual_traits"), dict) else {},
        lock_strength=_string(item.get("lock_strength")) or "high",
    )


def _with_missing_characters(
    characters: tuple[CharacterDesign, ...],
    scenes: tuple[DevelopedScene, ...],
) -> tuple[CharacterDesign, ...]:
    defined = {_character_key(character.id) for character in characters}
    missing = sorted(
        {
            character_id
            for scene in scenes
            for character_id in scene.characters
            if character_id.strip() and _character_key(character_id) not in defined
        }
    )
    generated = tuple(_placeholder_character(character_id, scenes) for character_id in missing)
    return (*characters, *generated)


def _placeholder_character(character_id: str, scenes: tuple[DevelopedScene, ...]) -> CharacterDesign:
    scene_titles = [
        scene.title
        for scene in scenes
        if character_id in scene.characters
    ]
    context = ", ".join(scene_titles[:3]) or "the story scenes"
    return CharacterDesign(
        id=character_id,
        name=character_id.replace("_", " ").replace("-", " ").title(),
        description=f"Recurring character appearing in {context}.",
        prompt=(
            f"Reusable cinematic reference portrait for {character_id}, consistent face, wardrobe, "
            "era, and emotional presence based on the developed script."
        ),
        visual_traits={"scene_context": context},
        lock_strength="medium",
    )


def _scene_visual_fallback(visual: dict[str, Any], row: dict[str, Any]) -> str | None:
    return (
        _clean(visual.get("prompt"))
        or _clean(row.get("story_beat"))
        or _clean(row.get("voiceover"))
        or _clean(row.get("title"))
    )


def _development_brief(context: DevelopmentChainContext) -> dict[str, Any]:
    return {
        "producer": artifact_data(context, "producer"),
        "story_editor": {
            key: value
            for key, value in artifact_data(context, "story_editor").items()
            if key != "enhanced_story"
        },
    }


def _creative_treatment(context: DevelopmentChainContext) -> dict[str, Any]:
    return {
        "visual_director": {"scene_count": len(_list(artifact_data(context, "visual_director").get("visuals")))},
        "sound_music_designer": artifact_data(context, "sound_music_designer"),
    }


def _production_title(request, producer_data: dict[str, Any]) -> str:
    raw_title = request.title or request.path.stem.replace("-", " ").replace("_", " ").title()
    if _is_specific_title(raw_title):
        return raw_title
    subject = _infer_subject_title(request.body, _string(producer_data.get("source_type")))
    return subject or raw_title or "Untitled Production"


def _is_specific_title(value: str | None) -> bool:
    normalized = (value or "").strip().lower()
    return bool(normalized and normalized not in {"story", "untitled", "script", "episode"})


def _infer_subject_title(body: str, source_type: str) -> str | None:
    lowered = body.lower()
    if "widow" in lowered and "zarephath" in lowered:
        return "The Widow of Zarephath"
    if source_type == "biblical_story":
        return "The Hidden Witness"
    return None


def _dedupe_characters(characters: tuple[CharacterDesign, ...]) -> tuple[CharacterDesign, ...]:
    merged: dict[str, CharacterDesign] = {}
    for character in characters:
        key = _character_key(character.id)
        current = merged.get(key)
        if current is None:
            merged[key] = character
            continue
        merged[key] = CharacterDesign(
            id=current.id,
            name=current.name or character.name,
            description=current.description or character.description,
            prompt=current.prompt or character.prompt,
            visual_traits={**character.visual_traits, **current.visual_traits},
            lock_strength=_strongest_lock(current.lock_strength, character.lock_strength),
        )
    return tuple(merged.values())


def _character_aliases(characters: tuple[CharacterDesign, ...]) -> dict[str, str]:
    aliases: dict[str, str] = {}
    for character in characters:
        canonical = character.id
        for value in (character.id, character.name):
            if value:
                aliases[_character_key(value)] = canonical
    return aliases


def _normalize_scene_characters(values: list[str], aliases: dict[str, str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        canonical = aliases.get(_character_key(value), _canonical_character_id(value))
        key = _character_key(canonical)
        if not key or key in seen or not _is_character_name(canonical):
            continue
        result.append(canonical)
        seen.add(key)
    return result


def _canonical_character_id(value: str) -> str:
    stripped = _normalize_text(value).strip()
    key = _character_key(stripped)
    aliases = {
        "widow zarephath": "Widow of Zarephath",
        "widow of zarephath": "Widow of Zarephath",
        "widows son": "Widow's Son",
        "widow son": "Widow's Son",
        "the son": "Widow's Son",
        "nazareth crowd": "Nazareth Crowd",
    }
    if key in aliases:
        return aliases[key]
    if stripped.lower() in {"elijah", "ahab", "jesus"}:
        return stripped.title()
    return stripped


def _is_reference_subject(item: dict[str, Any]) -> bool:
    raw = " ".join(
        _string(item.get(key))
        for key in ("id", "name", "description")
        if _string(item.get(key))
    )
    lowered = raw.lower()
    blocked_prefixes = ("prop-", "place-", "brand-", "style-", "palette-", "object-")
    identifier = _string(item.get("id")).lower()
    if identifier.startswith(blocked_prefixes):
        return False
    if any(word in lowered for word in ("palette system", "motif system", "clay jar", "oil cruse", "flat cake", "two sticks", "gate of", "house interior", "synagogue")):
        return False
    return _is_character_name(_canonical_character_id(_string(item.get("id")) or _string(item.get("name"))))


def _is_character_name(value: str) -> bool:
    lowered = value.lower()
    blocked = ("jar", "oil", "cruse", "stick", "gate", "house", "synagogue", "palette", "motif", "bread", "cake")
    return bool(value.strip()) and not any(word in lowered for word in blocked)


def _character_key(value: str) -> str:
    normalized = _normalize_text(value).lower()
    normalized = normalized.replace("'s", "s")
    normalized = normalized.replace("\u2019s", "s")
    return " ".join(re.findall(r"[a-z0-9]+", normalized))


def _strongest_lock(left: str, right: str) -> str:
    order = {"low": 0, "medium": 1, "high": 2}
    return left if order.get(left, 2) >= order.get(right, 2) else right


def _by_scene(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result = {}
    for item in items:
        scene_id = _string(item.get("scene_id"))
        if scene_id:
            result[_script_scene_ref(scene_id)] = item
    return result


def _by_sfx_scene(items: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result = {}
    for item in items:
        scene_id = _string(item.get("scene_id")) or _scene_id_from_clip_id(_string(item.get("start_clip_id")))
        if scene_id:
            result[_script_scene_ref(scene_id)] = item
    return result


def _scene_id_from_clip_id(clip_id: str) -> str:
    if re.fullmatch(r"(?:scene[-_]?)?s?\d+", clip_id.strip(), re.IGNORECASE):
        return _canonical_scene_ref(clip_id)
    match = re.fullmatch(r"(.+?)[-_]clip[-_]\d+", clip_id.strip(), re.IGNORECASE)
    if match:
        return _canonical_scene_ref(match.group(1))
    return ""


def _canonical_scene_ref(scene_id: str) -> str:
    beat_match = re.fullmatch(r"scene[-_]?b(\d+)", scene_id.strip(), re.IGNORECASE)
    if beat_match:
        return f"scene_{int(beat_match.group(1)):02d}"
    match = re.fullmatch(r"(?:scene[-_]?)?s?(\d+)", scene_id.strip(), re.IGNORECASE)
    if match:
        return f"scene_{int(match.group(1)):02d}"
    return scene_id.replace("-", "_")


def _canonical_clip_id(clip_id: str) -> str:
    if not clip_id:
        return clip_id
    scene_match = re.fullmatch(r"((?:scene[-_]?)?s?\d+)", clip_id.strip(), re.IGNORECASE)
    if scene_match:
        return f"{_script_scene_ref(scene_match.group(1))}_clip_01"
    match = re.fullmatch(r"((?:scene[-_]?)?s?\d+)[-_]clip[-_](\d+)", clip_id.strip(), re.IGNORECASE)
    if not match:
        return clip_id
    return f"{_script_scene_ref(match.group(1))}_clip_{int(match.group(2)):02d}"


def _script_scene_ref(scene_id: str) -> str:
    beat_match = re.fullmatch(r"scene[-_]?b(\d+)", scene_id.strip(), re.IGNORECASE)
    if beat_match:
        return f"scene_{int(beat_match.group(1)):02d}"
    match = re.fullmatch(r"(?:scene[-_]?)?s?(\d+)", scene_id.strip(), re.IGNORECASE)
    if match:
        return f"scene_{int(match.group(1)):02d}"
    return scene_id.replace("-", "_")


def _list(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _string_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [_normalize_text(item).strip() for item in value if isinstance(item, str) and _normalize_text(item).strip()]
    if isinstance(value, str):
        return [_normalize_text(item).strip() for item in value.split(",") if _normalize_text(item).strip()]
    return []


def _clean(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = _normalize_text(value).strip()
    return normalized if normalized else None


def _clip_type(value: str | None) -> str:
    normalized = (value or "still").strip().lower()
    return normalized if normalized in {"still", "video"} else "still"


def _transition(value: str | None) -> str | None:
    normalized = _token(value)
    if normalized in _TRANSITIONS:
        return normalized
    if not normalized:
        return None
    if "dissolve" in normalized or "cross" in normalized:
        return "dissolve"
    if "fade" in normalized:
        return "fade"
    if "wipe" in normalized and "right" in normalized:
        return "wipe_right"
    if "wipe" in normalized:
        return "wipe_left"
    if "slide" in normalized and "right" in normalized:
        return "slide_right"
    if "slide" in normalized:
        return "slide_left"
    if "cut" in normalized:
        return "cut"
    return "dissolve"


def _ken_burns(value: str | None) -> str | None:
    normalized = _token(value)
    if normalized in KEN_BURNS_VARIANTS:
        return normalized
    if not normalized:
        return None
    if "hold" in normalized or "still" in normalized:
        return "hold"
    if "pull" in normalized or "zoom_out" in normalized or "zoom out" in normalized:
        return "slow_zoom_out"
    if "pan" in normalized and "left" in normalized:
        return "pan_left"
    if "pan" in normalized and "right" in normalized:
        return "pan_right"
    if "pan" in normalized and "up" in normalized:
        return "pan_up"
    if "pan" in normalized and "down" in normalized:
        return "pan_down"
    if "pan" in normalized:
        return "subtle_pan_right"
    if "push" in normalized or "zoom" in normalized or "micro" in normalized:
        return "slow_zoom_in"
    return "subtle_zoom_in"


def _fit(value: str | None, clip_type: str) -> str | None:
    normalized = _token(value)
    allowed = _MOTION_FITS if clip_type == "video" else _STILL_FITS
    if normalized in allowed:
        return normalized
    if not normalized:
        return "loop" if clip_type == "video" else "cover"
    if clip_type == "video":
        return "trim" if "trim" in normalized else "loop"
    return "contain" if "contain" in normalized else "cover"


def _shot_type(value: str | None) -> str | None:
    normalized = _token(value)
    if normalized in _SHOT_TYPES:
        return normalized
    if normalized in {"wide", "wide_shot", "establish"}:
        return "establishing"
    if normalized in {"close", "close_up", "portrait"}:
        return "closeup"
    if normalized in {"object", "hands"}:
        return "detail"
    return None


def _edit(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    edit: dict[str, Any] = {}
    emphasis = _token(_clean(value.get("emphasis")))
    if emphasis in _EDIT_EMPHASIS:
        edit["emphasis"] = emphasis
    cut_style = _token(_clean(value.get("cut_style")))
    if cut_style in _CUT_STYLES:
        edit["cut_style"] = cut_style
    hold_after_sec = _nonnegative_float(value.get("hold_after_sec"))
    if hold_after_sec is not None:
        edit["hold_after_sec"] = hold_after_sec
    silence_after_sec = _nonnegative_float(value.get("silence_after_sec"))
    if silence_after_sec is not None:
        edit["silence_after_sec"] = silence_after_sec
    return edit or None


def _camera(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    camera: dict[str, Any] = {}
    move = _token(_clean(value.get("move")))
    if move in _CAMERA_MOVES:
        camera["move"] = move
    intensity = _token(_clean(value.get("intensity")))
    if intensity in _CAMERA_INTENSITIES:
        camera["intensity"] = intensity
    anchor = _token(_clean(value.get("anchor")))
    if anchor in _CAMERA_ANCHORS:
        camera["anchor"] = anchor
    settle_last_sec = _nonnegative_float(value.get("settle_last_sec"))
    if settle_last_sec is not None:
        camera["settle_last_sec"] = settle_last_sec
    return camera or None


def _grade(value: Any) -> dict[str, str] | None:
    if not isinstance(value, dict):
        return None
    grade: dict[str, str] = {}
    temperature = _token(_clean(value.get("temperature")))
    if temperature in _GRADE_TEMPERATURES:
        grade["temperature"] = temperature
    contrast = _token(_clean(value.get("contrast")))
    if contrast in _GRADE_CONTRASTS:
        grade["contrast"] = contrast
    saturation = _token(_clean(value.get("saturation")))
    if saturation in _GRADE_SATURATIONS:
        grade["saturation"] = saturation
    vignette = _token(_clean(value.get("vignette")))
    if vignette in _GRADE_VIGNETTES:
        grade["vignette"] = vignette
    grain = _token(_clean(value.get("grain")))
    if grain in _GRADE_GRAINS:
        grade["grain"] = grain
    return grade or None


def _nonnegative_float(value: Any) -> float | None:
    parsed = _float(value)
    if parsed is None:
        return None
    return max(0.0, parsed)


def _token(value: str | None) -> str:
    return (value or "").strip().lower().replace("-", "_")


def _string(value: Any) -> str:
    return _normalize_text(value).strip() if isinstance(value, str) else ""


def _normalize_text(value: str) -> str:
    replacements = {
        "\u00c3\u00a2\u00e2\u201a\u00ac\u00e2\u201e\u00a2": "\u2019",
        "\u00c3\u00a2\u00e2\u201a\u00ac\u00cb\u0153": "\u2018",
        "\u00c3\u00a2\u00e2\u201a\u00ac\u00c5\u201c": "\u201c",
        "\u00c3\u00a2\u00e2\u201a\u00ac\u00c2\u009d": "\u201d",
        "\u00c3\u00a2\u00e2\u201a\u00ac\u00e2\u20ac\u009d": "\u2014",
        "\u00c3\u00a2\u00e2\u201a\u00ac\u00e2\u20ac\u0153": "\u2013",
        "\u00c3\u00a2\u00e2\u201a\u00ac\u00c2\u00a6": "\u2026",
        "\u00e2\u20ac\u2122": "\u2019",
        "\u00e2\u20ac\u02dc": "\u2018",
        "\u00e2\u20ac\u0153": "\u201c",
        "\u00e2\u20ac\u009d": "\u201d",
        "\u00e2\u20ac\u201d": "\u2014",
        "\u00e2\u20ac\u201c": "\u2013",
        "\u00e2\u20ac\u00a6": "\u2026",
        "\u00c2 ": " ",
    }
    normalized = _repair_mojibake_runs(value)
    for source, target in replacements.items():
        normalized = normalized.replace(source, target)
    return normalized


def _repair_mojibake_runs(value: str) -> str:
    return re.sub(
        r"[^\x00-\x7F]+",
        lambda match: _repair_mojibake_segment(match.group(0)),
        value,
    )


def _repair_mojibake_segment(value: str) -> str:
    if not _looks_like_mojibake(value):
        return value
    repaired = value
    for _ in range(3):
        try:
            candidate = repaired.encode("cp1252").decode("utf-8")
        except UnicodeError:
            break
        if candidate == repaired or _mojibake_score(candidate) > _mojibake_score(repaired):
            break
        repaired = candidate
        if not _looks_like_mojibake(repaired):
            break
    return repaired


def _looks_like_mojibake(value: str) -> bool:
    return any(marker in value for marker in ("\u00c3", "\u00c2", "\u00e2", "\ufffd"))


def _mojibake_score(value: str) -> int:
    return sum(value.count(marker) for marker in ("\u00c3", "\u00c2", "\u00e2", "\ufffd"))

    replacements = {
        "â€™": "'",
        "â€˜": "'",
        "â€œ": '"',
        "â€": '"',
        "â€”": "-",
        "â€“": "-",
        "â€¦": "...",
        "’": "'",
        "‘": "'",
        "“": '"',
        "”": '"',
    }
    normalized = value
    for source, target in replacements.items():
        normalized = normalized.replace(source, target)
    return normalized
