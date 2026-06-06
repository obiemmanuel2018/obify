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
    profile = _presentation_profile(content_mode=content_mode, format_profile=format_profile)
    if profile == "finance":
        return [
            (
                "Finance visuals: show markets, policy, business operations, prices, documents, charts, terminals, "
                "trading desks, factories, consumers, logistics, or macroeconomic evidence as realistic scene media."
            ),
            (
                "Do not bake chart labels, tickers, lower-thirds, headlines, source boxes, or numbers into generated images; "
                "Remotion owns all screen text and data highlights."
            ),
            (
                "Avoid fake exchange logos, real company logos, fabricated financial documents, celebrity executives, "
                "and unreadable dashboard clutter. Use neutral evidence-led visuals with clean negative space."
            ),
        ]
    if profile == "tech_review":
        return [
            (
                "Tech review visuals: show product category, test setup, user context, comparison surface, device detail, "
                "interface category, durability, battery, camera, performance, or repair evidence in a realistic setting."
            ),
            (
                "Do not include readable specs, callout labels, UI panels, product scores, logos, or review verdict text in generated media; "
                "Remotion renders those overlays."
            ),
            (
                "Avoid fake brand claims, proprietary UI, fabricated logos, and advertising-style glamour unless approved media supplies the exact asset."
            ),
        ]
    if profile == "education":
        return [
            (
                "Education visuals: create clear explainer media with real-world objects, diagrams as physical props, maps, models, "
                "workspaces, labs, classrooms, documents, or process evidence."
            ),
            (
                "Avoid childish clipart, cartoon classroom graphics, dense infographic walls, and readable baked-in labels; "
                "leave clean space for Remotion to add the single headline, support line, and highlight."
            ),
        ]
    if profile == "sports":
        return [
            (
                "Sports visuals: use generic sports action, training, field/court details, crowd atmosphere, equipment, tactical boards, "
                "or momentum cues without identifiable players, team logos, league marks, or broadcast trademarks."
            ),
            (
                "Do not bake score bugs, team names, jersey branding, headlines, lower-thirds, or stat labels into generated images; "
                "Remotion handles all screen text."
            ),
        ]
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


def _presentation_profile(*, content_mode: str | None, format_profile: str | None) -> str:
    for value in (format_profile, content_mode):
        if not value:
            continue
        normalized = value.strip().lower().replace("-", "_")
        aliases = {
            "reported_update": "news",
            "news_report": "news",
            "market_explainer": "finance",
            "macro": "finance",
            "macroeconomic": "finance",
            "microeconomic": "finance",
            "economics": "finance",
            "business": "finance",
            "markets": "finance",
            "tech": "tech_review",
            "technology": "tech_review",
            "product_review": "tech_review",
            "review": "tech_review",
            "explainer": "education",
            "educational": "education",
            "sports_report": "sports",
            "sport": "sports",
        }
        candidate = aliases.get(normalized, normalized)
        if candidate in {"news", "documentary", "storytelling", "finance", "tech_review", "education", "sports"}:
            return candidate
    return "documentary"
