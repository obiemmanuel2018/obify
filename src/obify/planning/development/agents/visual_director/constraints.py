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
    visual_strategy = settings.development.visual_strategy
    budgets = settings.development.budgets
    motion_budget = budgets.motion_scenes
    still_clip_budget = budgets.still_clips_per_scene
    max_motion_clips = motion_budget.count if motion_budget.mode in {"max", "exact"} else None
    max_visual_clips_per_scene = still_clip_budget.count if still_clip_budget.count >= 0 else None
    allowed_clip_types = ["still"]
    if visual_strategy.motion.mode != "off" and not (
        motion_budget.mode == "max" and motion_budget.count <= 0
    ):
        allowed_clip_types.append("motion")
    if visual_strategy.video.mode != "off":
        allowed_clip_types.append("video")
    visual_rules = [
        "Use type='still' for ordinary generated images.",
        "Use type='motion' only for high-impact moments where movement materially improves the beat.",
        "Use type='video' when the beat calls for source footage, b-roll, interview material, or generated text-to-video.",
        "Use approved source media before generated media when media_context offers a publishable candidate for the beat.",
        "Set ideal_media_type to the best creative medium even when budget forces type to still or motion.",
        "Set selection_reason whenever type, ideal_media_type, fallback_media_type, or cost_priority affects production.",
        "When motion is not allowed, express camera movement through ken_burns on still clips.",
        "Treat strategy targets as quality/cost guidance, not a reason to weaken scene coverage.",
        "Choose directorial metadata only from directorial_metadata.",
    ]
    pacing = visual_pacing_contract(content_mode=content_mode, format_profile=format_profile)
    visual_rules.extend(
        [
            (
                "Plan visual beats at the pace of narration: create a new clip every "
                f"{pacing['min_seconds_per_beat']}-{pacing['max_seconds_per_beat']} seconds, or roughly every "
                f"{pacing['min_words_per_beat']}-{pacing['max_words_per_beat']} spoken words, unless an evidence image "
                "needs a longer readable hold."
            ),
            (
                "Never rely on one still for a long scene; a single-clip scene is acceptable only when the scene is "
                f"under {pacing['single_clip_max_seconds']} seconds or the visual is a chart, document, map, or key evidence hold."
            ),
            "Every clip must have an exact anchor_text phrase from the voiceover so timing can be inferred.",
            (
                "When a visual cap conflicts with pacing, keep the strongest distinct beats and avoid "
                "repeating the same subject or composition."
            ),
        ]
    )
    visual_rules.extend(_profile_visual_rules(content_mode=content_mode, format_profile=format_profile))
    if max_visual_clips_per_scene is not None:
        visual_rules.insert(
            3,
            "Stay near max_visual_clips_per_scene when possible, but prioritize coherent narration-led coverage.",
        )
    return {
        "media_strategy": {
            "stills": {
                "max_per_scene": visual_strategy.stills.max_per_scene,
            },
            "motion": {
                "mode": visual_strategy.motion.mode,
                "target_per_episode": visual_strategy.motion.target_per_episode,
            },
            "video": {
                "mode": visual_strategy.video.mode,
                "target_per_episode": visual_strategy.video.target_per_episode,
            },
        },
        "visuals": {
            "allowed_clip_types": allowed_clip_types,
            "max_motion_clips": max_motion_clips,
            "max_visual_clips_per_scene": max_visual_clips_per_scene,
            "motion_selection_strategy": motion_budget.strategy,
            "video_selection_strategy": "source_or_high_impact",
            "still_clip_density_strategy": still_clip_budget.strategy,
            "visual_beat_pacing": pacing,
            "supported_transitions": list(get_args(TransitionIn)),
            "supported_ken_burns": list(KEN_BURNS_VARIANTS),
            "supported_still_fits": list(get_args(StillFit)),
            "supported_motion_fits": list(get_args(MotionFit)),
            "supported_video_fits": list(get_args(MotionFit)),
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


def visual_pacing_contract(
    *,
    content_mode: str | None,
    format_profile: str | None,
) -> dict[str, Any]:
    profile = _presentation_profile(content_mode=content_mode, format_profile=format_profile)
    contracts: dict[str, dict[str, Any]] = {
        "news": {
            "profile": "news",
            "min_seconds_per_beat": 5,
            "max_seconds_per_beat": 8,
            "min_words_per_beat": 22,
            "max_words_per_beat": 36,
            "single_clip_max_seconds": 8,
            "evidence_hold_max_seconds": 14,
            "rhythm": "direct evidence and current consequence",
        },
        "finance": {
            "profile": "finance",
            "min_seconds_per_beat": 7,
            "max_seconds_per_beat": 12,
            "min_words_per_beat": 30,
            "max_words_per_beat": 52,
            "single_clip_max_seconds": 10,
            "evidence_hold_max_seconds": 18,
            "rhythm": "markets, documents, charts, and business impact",
        },
        "tech_review": {
            "profile": "tech_review",
            "min_seconds_per_beat": 5,
            "max_seconds_per_beat": 9,
            "min_words_per_beat": 22,
            "max_words_per_beat": 40,
            "single_clip_max_seconds": 8,
            "evidence_hold_max_seconds": 14,
            "rhythm": "product, process, feature, and comparison beats",
        },
        "education": {
            "profile": "education",
            "min_seconds_per_beat": 8,
            "max_seconds_per_beat": 14,
            "min_words_per_beat": 34,
            "max_words_per_beat": 60,
            "single_clip_max_seconds": 10,
            "evidence_hold_max_seconds": 18,
            "rhythm": "one concept per visual example",
        },
        "sports": {
            "profile": "sports",
            "min_seconds_per_beat": 4,
            "max_seconds_per_beat": 7,
            "min_words_per_beat": 18,
            "max_words_per_beat": 32,
            "single_clip_max_seconds": 7,
            "evidence_hold_max_seconds": 12,
            "rhythm": "faster momentum, tactics, action, and reaction",
        },
        "documentary": {
            "profile": "documentary",
            "min_seconds_per_beat": 9,
            "max_seconds_per_beat": 16,
            "min_words_per_beat": 40,
            "max_words_per_beat": 70,
            "single_clip_max_seconds": 12,
            "evidence_hold_max_seconds": 22,
            "rhythm": "slower cinematic observation and source context",
        },
        "storytelling": {
            "profile": "storytelling",
            "min_seconds_per_beat": 8,
            "max_seconds_per_beat": 14,
            "min_words_per_beat": 34,
            "max_words_per_beat": 62,
            "single_clip_max_seconds": 12,
            "evidence_hold_max_seconds": 18,
            "rhythm": "emotional continuity and meaningful story turns",
        },
    }
    return contracts.get(profile, contracts["documentary"])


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
            "Never publish a discovered URL directly or imply a generated visual is real footage.",
            (
                "Use photoreal editorial b-roll, documentary stills, or evidence-led cutaways that show the story through "
                "places, objects, processes, documents, markets, weather, technology, facilities, or public spaces."
            ),
            (
                "Generated media must be visual-only: no headlines, lower-thirds, broadcast frames, article pages, screenshots, "
                "social posts, watermarks, source boxes, readable documents, exact logos, UI screens, chart labels, or fake maps."
            ),
            (
                "Do not invent unverified people, quotes, officials, crowds, disasters, crime scenes, protests, arrests, "
                "explosions, product defects, or events unless supplied as approved production media."
            ),
            (
                "Keep frames alive and broadcast-safe with real-world detail, purposeful foreground objects, active workspaces, "
                "natural light, credible camera perspective, environmental motion cues, and clean negative space for Remotion text."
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
            "educational_explainer": "education",
            "educational": "education",
            "sports_report": "sports",
            "sport": "sports",
        }
        candidate = aliases.get(normalized, normalized)
        if candidate in {"news", "documentary", "storytelling", "finance", "tech_review", "education", "sports"}:
            return candidate
    return "documentary"
