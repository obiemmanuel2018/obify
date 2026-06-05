from __future__ import annotations

from typing import Any, get_args

from obify.core.models import (
    KEN_BURNS_VARIANTS,
    CameraAnchor,
    CameraIntensity,
    CameraMove,
    EditCutStyle,
    EditEmphasis,
    GradeContrast,
    GradeGrain,
    GradeSaturation,
    GradeTemperature,
    GradeVignette,
    MotionFit,
    ShotType,
    StillFit,
    TransitionIn,
)
from obify.core.settings import PlanningSettings
from obify.planning.development.pipeline.context import DevelopmentChainContext


def constraints(settings: PlanningSettings) -> dict[str, Any]:
    return _constraints(settings)


def contextual_constraints(
    settings: PlanningSettings,
    context: DevelopmentChainContext,
) -> dict[str, Any]:
    return _constraints(
        settings,
        content_mode=context.request.content_mode,
        format_profile=context.request.format_profile,
    )


def _constraints(
    settings: PlanningSettings,
    *,
    content_mode: str | None = None,
    format_profile: str | None = None,
) -> dict[str, Any]:
    budgets = settings.development.budgets
    motion_budget = budgets.motion_scenes
    still_clip_budget = budgets.still_clips_per_scene
    max_motion_clips = motion_budget.count if motion_budget.mode in {"max", "exact"} else None
    max_visual_clips_per_scene = still_clip_budget.count if still_clip_budget.count >= 0 else None
    visual_rules = [
        "Use type='still' for ordinary generated images.",
        "Use type='motion' only when media_limits.motion_scenes allows it.",
        "When motion is not allowed, express camera movement through ken_burns on still clips.",
        "Choose directorial metadata only from directorial_metadata.",
    ]
    visual_rules.extend(_profile_visual_rules(content_mode=content_mode, format_profile=format_profile))
    if max_visual_clips_per_scene is not None:
        visual_rules.insert(3, "Do not exceed max_visual_clips_per_scene.")
    return {
        "media_limits": {
            "motion_scenes": motion_budget.count,
            "still_clips_per_scene": still_clip_budget.count,
        },
        "visuals": {
            "allowed_clip_types": (
                ["still"]
                if motion_budget.mode == "max" and motion_budget.count <= 0
                else ["still", "motion"]
            ),
            "max_motion_clips": max_motion_clips,
            "max_visual_clips_per_scene": max_visual_clips_per_scene,
            "motion_selection_strategy": motion_budget.strategy,
            "still_clip_density_strategy": still_clip_budget.strategy,
            "supported_transitions": list(get_args(TransitionIn)),
            "supported_ken_burns": list(KEN_BURNS_VARIANTS),
            "supported_still_fits": list(get_args(StillFit)),
            "supported_motion_fits": list(get_args(MotionFit)),
            "directorial_metadata": {
                "shot_type": list(get_args(ShotType)),
                "edit": {
                    "emphasis": list(get_args(EditEmphasis)),
                    "cut_style": list(get_args(EditCutStyle)),
                    "hold_after_sec": "number >= 0",
                    "silence_after_sec": "number >= 0",
                },
                "camera": {
                    "move": list(get_args(CameraMove)),
                    "intensity": list(get_args(CameraIntensity)),
                    "anchor": list(get_args(CameraAnchor)),
                    "settle_last_sec": "number >= 0",
                },
                "grade": {
                    "temperature": list(get_args(GradeTemperature)),
                    "contrast": list(get_args(GradeContrast)),
                    "saturation": list(get_args(GradeSaturation)),
                    "vignette": list(get_args(GradeVignette)),
                    "grain": list(get_args(GradeGrain)),
                },
            },
            "rules": visual_rules,
        }
    }


def _profile_visual_rules(
    *,
    content_mode: str | None,
    format_profile: str | None,
) -> list[str]:
    if content_mode == "news":
        return [
            "News visuals: never publish a discovered URL directly or imply a generated visual is real footage.",
            (
                "Use high-quality photoreal editorial images, realistic b-roll frames, or documentary/photojournalistic "
                "stills; avoid cartoons, vector art, generic concept art, decorative illustrations, glossy advertising, "
                "and fake cinematic fantasy."
            ),
            (
                "Make each image carry the story with concrete places, objects, evidence, processes, documents, "
                "markets, weather, technology, facilities, public spaces, charts, maps, or other verifiable visual facts."
            ),
            (
                "Do not invent unverified people, quotes, officials, crowds, disasters, crime scenes, protests, arrests, "
                "explosions, product defects, events, exact logos, readable documents, UI screens, charts, badges, or labels "
                "unless supplied as approved production media."
            ),
            (
                "Keep frames alive and broadcast-safe with real-world detail, purposeful foreground objects, active "
                "workspaces, natural light, credible camera perspective, environmental motion cues, and clean negative "
                "space for overlays."
            ),
            (
                "Avoid empty studio walls, blank newsroom sets, generic overlay plates, recreated copyrighted photos, "
                "screenshots, article pages, broadcast frames, social posts, celebrity likenesses, and publication-specific "
                "styles; use neutral cutaways or abstracted evidence when direct depiction is unsafe or unsupported."
            ),
        ]
    if content_mode == "review" or format_profile in {"tech_review"}:
        return [
            (
                "Review visuals: show the product, interface category, use context, comparison "
                "surface, or measured feature in a realistic setting."
            ),
            (
                "Avoid fake brand claims, readable proprietary UI, fabricated "
                "logos, and advertising-style glamour unless approved media supplies the exact asset."
            ),
        ]
    return [
        (
            "Documentary visuals: use cinematic documentary realism, archival texture, evidence-led compositions, "
            "and restrained symbolic visuals."
        ),
        (
            "Prioritize atmosphere, continuity, source context, period detail, and emotionally "
            "legible but grounded scenes."
        ),
        "Avoid news-broadcast shorthand unless the story itself requires it.",
    ]
