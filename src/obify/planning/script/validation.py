from __future__ import annotations

import re

from obify.core.models import KEN_BURNS_VARIANTS
from obify.planning.script.models import ScriptDocument, ScriptIssue

_STILL_FITS = {"cover", "contain"}
_MOTION_FITS = {"loop", "trim", "stretch"}
_TRANSITIONS = {"cut", "fade", "dissolve", "wipe_left", "wipe_right", "slide_left", "slide_right"}


def validate_script(
    document: ScriptDocument,
    *,
    max_visual_clips_per_scene: int | None = 6,
) -> tuple[ScriptIssue, ...]:
    issues: list[ScriptIssue] = []
    if not document.title:
        issues.append(ScriptIssue("warning", "script has no title in frontmatter or # heading"))
    if not document.scenes:
        issues.append(ScriptIssue("error", "script must contain at least one ## scene heading"))
        return tuple(issues)

    seen_ids: set[str] = set()
    clip_ids: set[str] = set()
    scene_ids: set[str] = set()
    for scene in document.scenes:
        if scene.id in seen_ids:
            issues.append(
                ScriptIssue(
                    "error",
                    f"duplicate scene id {scene.id!r}; use unique scene numbers",
                    scene.line,
                )
            )
        seen_ids.add(scene.id)
        scene_ids.add(scene.id)
        scene_clip_ids = [
            clip.id or f"{scene.id}_clip_{index:02d}"
            for index, clip in enumerate(scene.visual_clips, start=1)
        ] or [f"{scene.id}_clip_01"]
        for clip_id in scene_clip_ids:
            canonical_clip_id = _canonical_clip_id(clip_id)
            if canonical_clip_id in clip_ids:
                issues.append(
                    ScriptIssue(
                        "error",
                        f"duplicate visual clip id {clip_id!r}; use unique clip ids",
                        scene.line,
                    )
                )
            clip_ids.add(canonical_clip_id)
        if not any((scene.visual, scene.motion, scene.visual_clips)):
            issues.append(
                ScriptIssue(
                    "warning",
                    f"{scene.id} has no Visual, Visual Clips, or Motion note",
                    scene.line,
                )
            )
        if scene.visual_clips and scene.motion:
            issues.append(
                ScriptIssue(
                    "error",
                    f"{scene.id} cannot combine Visual Clips with scene-level Motion in this phase",
                    scene.line,
                )
            )
        if scene.visual_ken_burns and scene.visual_ken_burns not in KEN_BURNS_VARIANTS:
            issues.append(
                ScriptIssue(
                    "error",
                    f"{scene.id} has unsupported Ken Burns {scene.visual_ken_burns!r}",
                    scene.line,
                )
            )
        if scene.visual_fit and scene.visual_fit not in _STILL_FITS | _MOTION_FITS:
            issues.append(
                ScriptIssue("error", f"{scene.id} has unsupported Fit {scene.visual_fit!r}", scene.line)
            )
        if scene.transition_in and scene.transition_in not in _TRANSITIONS:
            issues.append(
                ScriptIssue(
                    "error",
                    f"{scene.id} has unsupported Transition In {scene.transition_in!r}",
                    scene.line,
                )
            )
        for index, clip in enumerate(scene.visual_clips, start=1):
            clip_type = clip.type.strip().lower()
            if clip_type not in {"still", "motion"}:
                issues.append(
                    ScriptIssue(
                        "error",
                        f"{scene.id} visual clip {index} has unsupported type {clip.type!r}",
                        scene.line,
                    )
                )
            if clip_type == "motion" and not clip.motion:
                issues.append(
                    ScriptIssue(
                        "error",
                        f"{scene.id} visual clip {index} type 'motion' requires a motion prompt",
                        scene.line,
                    )
                )
            if clip.ken_burns and clip.ken_burns not in KEN_BURNS_VARIANTS:
                issues.append(
                    ScriptIssue(
                        "error",
                        f"{scene.id} visual clip {index} has unsupported ken_burns {clip.ken_burns!r}",
                        scene.line,
                    )
                )
            allowed_fits = _MOTION_FITS if clip_type == "motion" else _STILL_FITS
            if clip.fit and clip.fit not in allowed_fits:
                issues.append(
                    ScriptIssue(
                        "error",
                        f"{scene.id} visual clip {index} has unsupported fit {clip.fit!r}",
                        scene.line,
                    )
                )
        if max_visual_clips_per_scene is not None and len(scene.visual_clips) > max_visual_clips_per_scene:
            issues.append(
                ScriptIssue(
                    "error",
                    f"{scene.id} uses {len(scene.visual_clips)} Visual Clips; "
                    f"keep multi-clip scenes to {max_visual_clips_per_scene} or fewer",
                    scene.line,
                )
            )
        if len(scene.visual_clips) > 1:
            every_clip_has_duration = all(
                bool(clip.duration and clip.duration.strip())
                for clip in scene.visual_clips
            )
            for index, clip in enumerate(scene.visual_clips, start=1):
                has_duration = bool(clip.duration and clip.duration.strip())
                has_anchor = bool(clip.anchor and clip.anchor.strip())
                if every_clip_has_duration:
                    continue
                if scene.voiceover is None:
                    issues.append(
                        ScriptIssue(
                            "error",
                            f"{scene.id} visual clip {index} needs explicit duration when the scene has no Voiceover",
                            scene.line,
                        )
                    )
                elif not has_anchor and not has_duration:
                    issues.append(
                        ScriptIssue(
                            "error",
                            f"{scene.id} visual clip {index} needs anchor or duration for timing alignment",
                            scene.line,
                        )
                    )
    for cue in document.sfx_cues:
        start_clip_id = _canonical_clip_id(cue.start_clip_id)
        if start_clip_id not in clip_ids:
            issues.append(
                ScriptIssue(
                    "error",
                    f"sfx cue {cue.id!r} references unknown start_clip_id {cue.start_clip_id!r}",
                )
            )
        end_clip_id = cue.end_clip_id or cue.start_clip_id
        if _canonical_clip_id(end_clip_id) not in clip_ids:
            issues.append(
                ScriptIssue(
                    "error",
                    f"sfx cue {cue.id!r} references unknown end_clip_id {end_clip_id!r}",
                )
            )
    for cue in document.ambience_cues:
        start_scene_id = _canonical_scene_ref(cue.start_scene_id)
        if start_scene_id not in scene_ids:
            issues.append(
                ScriptIssue(
                    "error",
                    f"ambience cue {cue.id!r} references unknown start_scene_id {cue.start_scene_id!r}",
                )
            )
        end_scene_id = cue.end_scene_id or cue.start_scene_id
        if _canonical_scene_ref(end_scene_id) not in scene_ids:
            issues.append(
                ScriptIssue(
                    "error",
                    f"ambience cue {cue.id!r} references unknown end_scene_id {end_scene_id!r}",
                )
            )
    return tuple(issues)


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
