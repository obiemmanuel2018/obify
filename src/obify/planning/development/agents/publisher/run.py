from __future__ import annotations

from obify.core.settings import PlanningSettings
from obify.planning.development.agents.base import RoleSpec
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult


SPEC = RoleSpec(
    role="publisher",
    title="YouTube Publisher",
    instructions=(
        "Create the final YouTube publishing package for the episode. Use the supplied episode files, "
        "channel publishing settings, timeline markers, research dossier, and source material as the source of truth. "
        "Optimize for honest YouTube discovery: clear promise, searchable wording, strong curiosity, credible sourcing, "
        "and a thumbnail concept that is clickable without misleading the viewer. "
        "If public figures are relevant, follow publishing_settings.thumbnail.public_figures exactly: include them only "
        "when central to the episode, do not imply fake events, fake documents, endorsements, or unsupported claims. "
        "Prefer primary and official sources in the description when sources are available. Do not stuff keywords. "
        "Chapters must use the supplied timeline markers when available, with YouTube timestamps in m:ss or h:mm:ss. "
        "Return only the requested structured data."
    ),
    expected_data={
        "selected_title": "string; strongest upload title, preferably <= 70 characters",
        "title_options": ["3-7 title options"],
        "description": "full YouTube description text including chapters and sources when available",
        "thumbnail": {
            "concept": "string",
            "brief": "resolved creative brief string",
            "prompt": "generation-ready 16:9 thumbnail prompt",
            "negative_prompt": "string",
            "text_overlay": "short overlay text or empty string",
            "composition_notes": "string",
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
)


def run(context: DevelopmentChainContext, settings: PlanningSettings) -> StageResult:
    del context, settings
    return StageResult(
        stage="publisher",
        summary="No local publisher package generated; external publisher agent is required.",
        data={},
    )
