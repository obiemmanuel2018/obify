from __future__ import annotations

import re
from typing import Any

from obify.core.models import KEN_BURNS_VARIANTS
from obify.core.settings import PlanningSettings
from obify.planning.development.models import DevelopedScript, StoryDevelopmentRequest
from obify.planning.development.renderer import render_developed_script
from obify.planning.script import ScriptParseError, parse_script, validate_script

_AUDIO_INTENTS = {"voiceover_led", "music_only", "ambient_only", "silence", "mixed"}
_STILL_FITS = {"cover", "contain"}
_MOTION_FITS = {"loop", "trim", "stretch"}
_VISUAL_PRIORITIES = {"high", "medium", "low"}
_MEDIA_PREFERENCES = {"still", "motion", "video", "any"}
_MEDIA_TYPES = {"still", "motion", "video", "source"}
_COST_PRIORITIES = {"high", "medium", "low"}
_TRANSITIONS = {"cut", "fade", "dissolve", "wipe_left", "wipe_right", "slide_left", "slide_right"}
_DURATION_RE = re.compile(
    r"^\s*\d+(?:\.\d+)?\s*(?:h|hr|hrs|hour|hours|m|min|mins|minute|minutes|s|sec|secs|second|seconds)?\s*$",
    re.IGNORECASE,
)


def validate_developed_script(
    script: DevelopedScript,
    *,
    settings: PlanningSettings | None = None,
) -> list[str]:
    errors: list[str] = []
    seen: set[str] = set()
    for scene in script.scenes:
        if scene.id in seen:
            errors.append(f"duplicate scene id {scene.id!r}")
        seen.add(scene.id)
        if not scene.title.strip():
            errors.append(f"{scene.id} missing title")
        if not _has_value(scene.visual) and not scene.visual_clips:
            errors.append(f"{scene.id} missing visual")
        if scene.visual_clips and scene.motion:
            errors.append(
                f"{scene.id} cannot combine visual_clips with scene-level motion in this phase"
            )
        if _has_value(scene.visual_ken_burns) and scene.visual_ken_burns not in KEN_BURNS_VARIANTS:
            errors.append(f"{scene.id} has unsupported visual_ken_burns {scene.visual_ken_burns!r}")
        if _has_value(scene.visual_fit) and scene.visual_fit not in _STILL_FITS | _MOTION_FITS:
            errors.append(f"{scene.id} has unsupported visual_fit {scene.visual_fit!r}")
        if _has_value(scene.transition_in) and scene.transition_in not in _TRANSITIONS:
            errors.append(f"{scene.id} has unsupported transition_in {scene.transition_in!r}")
        if _has_value(scene.estimated_voiceover_duration) and not _looks_like_duration(scene.estimated_voiceover_duration):
            errors.append(
                f"{scene.id} has invalid estimated_voiceover_duration {scene.estimated_voiceover_duration!r}"
            )
        errors.extend(_audio_intent_errors(scene))
        errors.extend(_visual_clip_errors(scene, settings or PlanningSettings()))
        if scene.voiceover is None and scene.audio_intent is None:
            errors.append(f"{scene.id} must declare voiceover or audio_intent")
    errors.extend(_character_reference_errors(script))
    errors.extend(_music_arc_errors(script))
    errors.extend(_sfx_cue_errors(script))
    errors.extend(_ambience_cue_errors(script))
    errors.extend(_budget_errors(script, settings or PlanningSettings()))
    return errors


def validate_rendered_script(
    script: DevelopedScript,
    *,
    request: StoryDevelopmentRequest,
    settings: PlanningSettings | None = None,
) -> list[str]:
    rendered = render_developed_script(script)
    try:
        document = parse_script(rendered, path=request.path.with_name("script.md"))
    except ScriptParseError as exc:
        return [f"rendered script parse error: {exc}"]
    return [
        script_issue_message(issue)
        for issue in validate_script(document)
        if issue.level == "error"
    ]


def script_issue_message(issue: Any) -> str:
    location = f"line {issue.line}: " if issue.line else ""
    return f"rendered script validation error: {location}{issue.message}"


def _character_reference_errors(script: DevelopedScript) -> list[str]:
    referenced = {
        character_id
        for scene in script.scenes
        for character_id in scene.characters
        if character_id.strip()
    }
    if not referenced:
        return []
    defined = {character.id for character in script.characters}
    missing = sorted(referenced - defined)
    if not missing:
        return []
    return [
        "top-level characters missing for scene character ids: "
        + ", ".join(repr(character_id) for character_id in missing)
    ]


def _budget_errors(script: DevelopedScript, settings: PlanningSettings) -> list[str]:
    budgets = settings.development.budgets
    music_count = len(script.music_arcs) or sum(1 for scene in script.scenes if _has_value(scene.music))
    sfx_count = len(script.sfx_cues) or sum(1 for scene in script.scenes if _has_value(scene.sfx))
    errors: list[str] = []
    motion_count = _motion_cue_count(script)
    video_count = _video_cue_count(script)
    checks = (
        ("motion_scenes", budgets.motion_scenes.mode, budgets.motion_scenes.count, motion_count),
        (
            "sfx_cues",
            budgets.sfx_cues.mode,
            budgets.sfx_cues.count,
            sfx_count,
        ),
    )
    for label, mode, count, actual in checks:
        if mode == "max" and count >= 0 and actual > count:
            errors.append(f"budget exceeded for {label}: expected at most {count}, got {actual}")
        if mode == "exact" and actual != count:
            errors.append(f"budget mismatch for {label}: expected exactly {count}, got {actual}")
    mode = budgets.music_tracks.mode
    count = budgets.music_tracks.count
    if mode == "max" and count >= 0 and music_count > count:
        errors.append(
            f"budget exceeded for music_tracks: expected at most {count}, got {music_count}"
        )
    if mode == "exact" and music_count != count:
        errors.append(
            f"budget mismatch for music_tracks: expected exactly {count}, got {music_count}"
        )
    video_strategy = settings.development.visual_strategy.video
    if video_strategy.mode == "off" and video_count:
        errors.append(f"budget exceeded for video_clips: expected at most 0, got {video_count}")
    if video_strategy.mode == "selective" and video_strategy.target_per_episode is not None:
        count = video_strategy.target_per_episode
        if video_count > count:
            errors.append(f"budget exceeded for video_clips: expected at most {count}, got {video_count}")
    return errors


def _music_arc_errors(script: DevelopedScript) -> list[str]:
    scene_ids = {scene.id for scene in script.scenes}
    errors: list[str] = []
    seen_arc_ids: set[str] = set()
    for arc in script.music_arcs:
        if arc.id in seen_arc_ids:
            errors.append(f"duplicate music arc id {arc.id!r}")
        seen_arc_ids.add(arc.id)
        if arc.start_scene_id not in scene_ids:
            errors.append(f"music arc {arc.id!r} references unknown start scene {arc.start_scene_id!r}")
        if arc.end_scene_id not in scene_ids:
            errors.append(f"music arc {arc.id!r} references unknown end scene {arc.end_scene_id!r}")
    return errors


def _sfx_cue_errors(script: DevelopedScript) -> list[str]:
    clip_ids: set[str] = set()
    for scene in script.scenes:
        for index, clip in enumerate(scene.visual_clips, start=1):
            clip_id = clip.id or f"{scene.id}_clip_{index:02d}"
            clip_ids.add(clip_id)
            clip_ids.add(_canonical_clip_id(clip_id))
    for scene in script.scenes:
        if not scene.visual_clips:
            clip_ids.add(f"{scene.id}_clip_01")
            clip_ids.add(f"{_canonical_scene_ref(scene.id)}_clip_01")
    errors: list[str] = []
    seen_cue_ids: set[str] = set()
    for cue in script.sfx_cues:
        if cue.id in seen_cue_ids:
            errors.append(f"duplicate sfx cue id {cue.id!r}")
        seen_cue_ids.add(cue.id)
        start_clip_id = _canonical_clip_id(cue.start_clip_id)
        if start_clip_id not in clip_ids:
            errors.append(f"sfx cue {cue.id!r} references unknown start clip {cue.start_clip_id!r}")
        raw_end_clip_id = cue.end_clip_id or cue.start_clip_id
        end_clip_id = _canonical_clip_id(raw_end_clip_id)
        if end_clip_id not in clip_ids:
            errors.append(f"sfx cue {cue.id!r} references unknown end clip {raw_end_clip_id!r}")
    return errors


def _ambience_cue_errors(script: DevelopedScript) -> list[str]:
    scene_ids = {scene.id for scene in script.scenes}
    errors: list[str] = []
    seen_cue_ids: set[str] = set()
    for cue in script.ambience_cues:
        if cue.id in seen_cue_ids:
            errors.append(f"duplicate ambience cue id {cue.id!r}")
        seen_cue_ids.add(cue.id)
        if cue.start_scene_id not in scene_ids:
            errors.append(
                f"ambience cue {cue.id!r} references unknown start scene {cue.start_scene_id!r}"
            )
        if cue.end_scene_id is not None and cue.end_scene_id not in scene_ids:
            errors.append(
                f"ambience cue {cue.id!r} references unknown end scene {cue.end_scene_id!r}"
            )
    return errors


def _canonical_clip_id(clip_id: str) -> str:
    scene_match = re.fullmatch(r"((?:scene[-_]?)?s?\d+)", clip_id.strip(), re.IGNORECASE)
    if scene_match:
        return f"{_canonical_scene_ref(scene_match.group(1))}_clip_01"
    match = re.fullmatch(r"((?:scene[-_]?)?s?\d+)[-_]clip[-_](\d+)", clip_id.strip(), re.IGNORECASE)
    if not match:
        return clip_id
    return f"{_canonical_scene_ref(match.group(1))}_clip_{int(match.group(2)):02d}"


def _canonical_scene_ref(scene_id: str) -> str:
    match = re.fullmatch(r"(?:scene[-_]?)?s?(\d+)", scene_id.strip(), re.IGNORECASE)
    if match:
        return f"scene_{int(match.group(1)):02d}"
    return scene_id.replace("-", "_")


def _visual_clip_errors(scene, settings: PlanningSettings) -> list[str]:
    errors: list[str] = []
    multi_clip = len(scene.visual_clips) > 1
    for index, clip in enumerate(scene.visual_clips, start=1):
        clip_type = clip.type.strip().lower()
        if clip_type not in {"still", "motion", "video"}:
            errors.append(f"{scene.id} visual clip {index} has unsupported type {clip.type!r}")
            continue
        if clip_type == "motion" and not (clip.motion and clip.motion.strip()):
            errors.append(f"{scene.id} visual clip {index} type 'motion' requires a motion prompt")
        if clip_type == "video" and not clip.source_path and not (clip.motion and clip.motion.strip()):
            errors.append(
                f"{scene.id} visual clip {index} type 'video' requires a motion prompt for generated video"
            )
        if _has_value(clip.ken_burns) and clip.ken_burns not in KEN_BURNS_VARIANTS:
            errors.append(f"{scene.id} visual clip {index} has unsupported ken_burns {clip.ken_burns!r}")
        allowed_fits = _MOTION_FITS if clip_type in {"motion", "video"} else _STILL_FITS
        if _has_value(clip.fit) and clip.fit not in allowed_fits:
            errors.append(f"{scene.id} visual clip {index} has unsupported fit {clip.fit!r}")
        if _has_value(clip.priority) and clip.priority not in _VISUAL_PRIORITIES:
            errors.append(f"{scene.id} visual clip {index} has unsupported priority {clip.priority!r}")
        if _has_value(clip.media_preference) and clip.media_preference not in _MEDIA_PREFERENCES:
            errors.append(
                f"{scene.id} visual clip {index} has unsupported media_preference {clip.media_preference!r}"
            )
        if _has_value(clip.ideal_media_type) and clip.ideal_media_type not in _MEDIA_TYPES:
            errors.append(
                f"{scene.id} visual clip {index} has unsupported ideal_media_type {clip.ideal_media_type!r}"
            )
        if _has_value(clip.fallback_media_type) and clip.fallback_media_type not in _MEDIA_TYPES:
            errors.append(
                f"{scene.id} visual clip {index} has unsupported fallback_media_type {clip.fallback_media_type!r}"
            )
        if _has_value(clip.cost_priority) and clip.cost_priority not in _COST_PRIORITIES:
            errors.append(
                f"{scene.id} visual clip {index} has unsupported cost_priority {clip.cost_priority!r}"
            )
        if _has_value(clip.duration):
            errors.append(
                f"{scene.id} visual clip {index} uses unsupported duration timing; use anchor"
            )
        if multi_clip and scene.voiceover is None:
            errors.append(
                f"{scene.id} visual clip {index} needs voiceover for anchor timing"
            )
        if multi_clip and scene.voiceover is not None and not _has_value(clip.anchor):
            errors.append(
                f"{scene.id} visual clip {index} needs duration or anchor for timing alignment"
            )
    return errors


def _has_value(value: str | None) -> bool:
    return bool(value and value.strip())


def _looks_like_duration(value: str) -> bool:
    return bool(_DURATION_RE.match(value))


def _audio_intent_errors(scene) -> list[str]:
    if scene.audio_intent is None:
        return []
    errors: list[str] = []
    intent = scene.audio_intent.strip().lower()
    if intent not in _AUDIO_INTENTS:
        return [f"{scene.id} has unsupported audio_intent {scene.audio_intent!r}"]
    has_voiceover = _has_value(scene.voiceover)
    if intent == "voiceover_led" and not has_voiceover:
        errors.append(f"{scene.id} audio_intent voiceover_led requires voiceover")
    if intent in {"music_only", "ambient_only", "silence"} and has_voiceover:
        errors.append(f"{scene.id} audio_intent {intent} should not include voiceover")
    if intent == "silence" and (_has_value(scene.music) or _has_value(scene.sfx)):
        errors.append(f"{scene.id} audio_intent silence should not include music or sfx")
    return errors


def _motion_cue_count(script: DevelopedScript) -> int:
    total = 0
    for scene in script.scenes:
        if _has_value(scene.motion):
            total += 1
        total += sum(
            1
            for clip in scene.visual_clips
            if clip.type.strip().lower() == "motion"
        )
    return total


def _video_cue_count(script: DevelopedScript) -> int:
    return sum(
        1
        for scene in script.scenes
        for clip in scene.visual_clips
        if clip.type.strip().lower() == "video"
    )
