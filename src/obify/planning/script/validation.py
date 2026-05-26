from __future__ import annotations

from obify.core.models import KEN_BURNS_VARIANTS
from obify.planning.script.models import ScriptDocument, ScriptIssue

_STILL_FITS = {"cover", "contain"}
_MOTION_FITS = {"loop", "trim", "stretch"}
_TRANSITIONS = {"cut", "fade", "dissolve", "wipe_left", "wipe_right", "slide_left", "slide_right"}


def validate_script(document: ScriptDocument) -> tuple[ScriptIssue, ...]:
    issues: list[ScriptIssue] = []
    if not document.title:
        issues.append(ScriptIssue("warning", "script has no title in frontmatter or # heading"))
    if not document.scenes:
        issues.append(ScriptIssue("error", "script must contain at least one ## scene heading"))
        return tuple(issues)

    seen_ids: set[str] = set()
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
        if len(scene.visual_clips) > 3:
            issues.append(
                ScriptIssue(
                    "error",
                    f"{scene.id} uses {len(scene.visual_clips)} Visual Clips; keep multi-clip scenes to 3 or fewer",
                    scene.line,
                )
            )
        motion_clip_count = sum(
            1 for clip in scene.visual_clips if clip.type.strip().lower() == "motion"
        )
        if motion_clip_count > 1:
            issues.append(
                ScriptIssue(
                    "error",
                    f"{scene.id} uses {motion_clip_count} motion clips; keep at most one motion clip per scene",
                    scene.line,
                )
            )
        if len(scene.visual_clips) > 1:
            for index, clip in enumerate(scene.visual_clips, start=1):
                has_duration = bool(clip.duration and clip.duration.strip())
                has_anchor = bool(clip.anchor and clip.anchor.strip())
                if scene.voiceover is None and not has_duration:
                    issues.append(
                        ScriptIssue(
                            "error",
                            f"{scene.id} visual clip {index} needs explicit duration when the scene has no Voiceover",
                            scene.line,
                        )
                    )
                elif scene.voiceover is not None and not (has_duration or has_anchor):
                    issues.append(
                        ScriptIssue(
                            "error",
                            f"{scene.id} visual clip {index} needs duration or anchor for timing alignment",
                            scene.line,
                        )
                    )
    return tuple(issues)
