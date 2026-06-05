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


def constraints(settings: PlanningSettings) -> dict[str, Any]:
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
