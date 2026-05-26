from __future__ import annotations

from obify.core.settings import PlanningSettings
from obify.planning.development.agents.base import RoleSpec
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult


SPEC = RoleSpec(
    role="producer",
    title="Development Producer",
    instructions=(
        "Act as the executive producer for the development chain. Make the source classification and production "
        "decisions yourself from the story, user frontmatter, and constraints. Infer the user's production intent, "
        "audience, tone, duration, truth sensitivity, creative risk, and development route, then create a production "
        "brief that downstream agents must follow. User-provided target duration, tone, audience, and constraints "
        "are binding unless they conflict with safety or source-truth requirements. Always provide target_duration "
        "and target_word_count together for ready stories; if the user did not provide duration, infer a realistic "
        "runtime from source depth, format, and audience expectations."
    ),
    expected_data={
        "source_type": "agent-chosen source classification; prefer stable ids such as biblical_story, educational_explainer, testimony, brand_story, documentary, fictional_short, sermon_clip, historical_story, story",
        "content_type": "agent-chosen production category; prefer faith_education, education, documentary, narrative, marketing, testimony, general",
        "user_intent": "string",
        "recommended_format": "string",
        "readiness": "ready | needs_story_edit | blocked",
        "target_duration": "required runtime string for ready stories, such as '8-12 minutes' or '60-90s'; null only when blocked",
        "target_word_count": "integer narration target for ready stories; null only when blocked",
        "audience": "string or null",
        "tone": "string or null",
        "route": "enhance_then_script | ask_user",
        "production_goal": "string",
        "risk_level": "low | medium | high",
        "truth_sensitivity": "low | medium | high",
        "source_strengths": ["string"],
        "source_gaps": ["string"],
        "must_preserve": ["string"],
        "development_strategy": {
            "story_editor": "string",
            "scene_writer": "string",
            "visual_director": "string",
            "sound_music_designer": "string",
        },
        "visual_constraints": ["string"],
        "audio_constraints": ["string"],
        "editorial_priorities": ["string"],
    },
)


def run(context: DevelopmentChainContext, settings: PlanningSettings) -> StageResult:
    request = context.request
    del settings
    word_count = len(request.body.split())
    readiness = "ready" if word_count >= 50 else "needs_story_edit" if request.body.strip() else "blocked"
    route = "enhance_then_script"
    title = request.title or request.path.stem.replace("-", " ").replace("_", " ").title()
    target_duration = request.target_duration
    audience = request.audience
    tone = request.tone
    data = {
        "source_type": "agent_decision_required",
        "content_type": "general",
        "user_intent": "agent must infer production intent from the source story",
        "recommended_format": "agent must choose the production format",
        "readiness": readiness,
        "target_duration": target_duration,
        "target_word_count": None,
        "audience": audience,
        "tone": tone,
        "route": route,
        "production_goal": f"Develop {title} into a production-ready narrated video after agent review.",
        "risk_level": "medium",
        "truth_sensitivity": "medium",
        "source_strengths": ["Agent provider was unavailable; downstream stages should inspect the source directly."],
        "source_gaps": _fallback_source_gaps(word_count, readiness),
        "must_preserve": ["Preserve the user's source meaning and explicit constraints."],
        "development_strategy": {
            "story_editor": "Infer the strongest scene-ready narrative while preserving source meaning.",
            "scene_writer": "Use the locked enhanced story as the source of truth for scene writing.",
            "visual_director": "Choose visuals from the locked scenes and production constraints.",
            "sound_music_designer": "Choose ambience, SFX, and music arcs from the locked scenes.",
        },
        "visual_constraints": ["Follow user visual_style and production constraints when provided."],
        "audio_constraints": ["Keep voiceover intelligible over music and SFX."],
        "editorial_priorities": [
            "Use the agent-produced story edit as the source of truth.",
            "Flag unsupported factual or interpretive claims before scripting.",
        ],
    }
    return StageResult(
        stage="producer",
        summary=f"Producer fallback prepared neutral brief; route={route}; word_count={word_count}.",
        data=data,
    )


def _fallback_source_gaps(word_count: int, readiness: str) -> list[str]:
    gaps = []
    if readiness == "needs_story_edit":
        gaps.append("Source is short and needs expansion before scene writing.")
    if word_count < 120:
        gaps.append("Scene count and duration will need inference.")
    return gaps
