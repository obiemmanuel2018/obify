from __future__ import annotations

from obify.core.settings import PlanningSettings
from obify.planning.development.agents.base import RoleSpec
from obify.planning.development.agents.publisher.constraints import (
    constraints,
    contextual_constraints,
)
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult


BASE_PUBLISHER_INSTRUCTIONS = (
    "Create the final YouTube publishing package for the episode. Use the supplied episode files, "
    "channel publishing settings, timeline markers, research dossier, and source material as the source of truth. "
    "Optimize for honest YouTube discovery: clear promise, searchable wording, strong curiosity, credible sourcing, "
    "and a thumbnail concept that is clickable without misleading the viewer. "
    "Follow production_constraints.publisher for title strategy, description strategy, profile-specific thumbnail hooks, "
    "mobile-readability rules, public-figure policy, and weak-thumbnail rejection checks. "
    "The thumbnail is not poster art or a scenic frame; it is a curiosity engine for a tiny mobile surface. "
    "Choose the hook type that best fits the episode/profile and build around one instantly readable visual question. "
    "Prefer primary and official sources in the description when sources are available. Do not stuff keywords. "
    "Chapters must use the supplied timeline markers when available, with YouTube timestamps in m:ss or h:mm:ss. "
    "Return only the requested structured data."
)


SPEC = RoleSpec(
    role="publisher",
    title="YouTube Publisher",
    instructions=BASE_PUBLISHER_INSTRUCTIONS,
    expected_data={
        "selected_title": "string; strongest upload title, preferably <= 70 characters",
        "title_options": ["3-7 title options"],
        "description": "full YouTube description text including chapters and sources when available",
        "thumbnail": {
            "concept": "curiosity-first thumbnail hook; include why it makes someone click, the one visual question, focal subject, and one-second emotion",
            "brief": "resolved creative brief string",
            "visual_hook": "the concrete visual contradiction, question, reveal, or consequence that makes the image clickable",
            "focal_subject": "the single dominant face, object, artifact, product, or scene element that must read first",
            "one_second_emotion": "the emotion the viewer should feel immediately, such as shock, doubt, urgency, curiosity, grief, or recognition",
            "prompt": "generation-ready 16:9 thumbnail prompt using the best hook type for the episode/profile, with a large readable subject, tension, contrast, mobile-safe composition, and no misleading elements",
            "negative_prompt": "exclude text artifacts, clutter, generic stock look, tiny subjects, weak contrast, misleading claims, and episode-inaccurate details",
            "text_overlay": "1-4 punchy words or empty string",
            "text_layout": "where exact text should be overlaid, with safe area, contrast treatment, and subject avoidance notes",
            "composition_notes": "mobile readability notes: focal hierarchy, text-safe area, contrast, and what must read at 120x68px",
            "color_contrast": "simple high-contrast palette direction, including background/foreground separation",
            "forbidden_visuals": ["episode-inaccurate or low-performing visual elements to avoid"],
            "public_figures": {
                "enabled": "boolean",
                "require_episode_relevance": "boolean",
                "policy": "string",
            },
        },
        "tags": ["search tags"],
        "hashtags": ["hashtags beginning with #"],
        "chapters": [{"time": "m:ss or h:mm:ss", "title": "chapter title"}],
        "sources": [{"label": "source label", "url": "source URL"}],
        "pinned_comment": "string",
        "seo_notes": ["string"],
        "upload_checklist": ["string"],
    },
    constraints_factory=constraints,
    contextual_constraints_factory=contextual_constraints,
)


def run(context: DevelopmentChainContext, settings: PlanningSettings) -> StageResult:
    del context, settings
    return StageResult(
        stage="publisher",
        summary="No local publisher package generated; external publisher agent is required.",
        data={},
    )
