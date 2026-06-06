from __future__ import annotations

from obify.core.settings import PlanningSettings
from obify.planning.development.agents.base import RoleSpec
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult


SPEC = RoleSpec(
    role="producer",
    title="Development Producer",
    instructions=(
        "Create the production brief that all downstream agents must follow. Classify the source, infer production "
        "intent, audience, tone, target duration, target word count, truth sensitivity, risk level, and route from "
        "the source material, frontmatter, content profile, format profile, and user constraints. "
        "User-provided duration, tone, audience, and constraints are "
        "binding unless they conflict with safety or source-truth requirements. "
        "For ready source material, always provide target_duration and target_word_count together; if duration is missing, "
        "infer a realistic runtime from source depth, format, and audience. "
        "Define the audience-facing production goal, must-preserve facts, allowed interpretation, must-not-invent "
        "boundaries, editorial priorities, and role strategy. For factual, faith, historical, educational, medical, "
        "legal, financial, or documentary sources, keep truth_sensitivity high when claims need grounding. "
        "For news content, frame the package around the strongest verified development, evidence, stakes, friction, "
        "affected sides, uncertainty, and what to watch next; do not treat it as fictional or character-led drama. "
        "When content.metadata.channel.mode is discovery_led or content.metadata.discovery.enabled is true, treat research "
        "as the episode-selection stage: compare candidate stories, choose the strongest supported angle, and make the "
        "chosen angle explicit before downstream agents write scenes. "
        "The brief should prevent drift before scripting, visuals, audio, or asset generation begin."
    ),
    expected_data={
        "source_type": "agent-chosen source classification; prefer stable ids such as news_report, reported_update, market_explainer, biblical_story, educational_explainer, testimony, brand_story, documentary, fictional_short, sermon_clip, historical_story, story",
        "content_type": "agent-chosen production category; prefer news, reported_update, analysis, faith_education, education, documentary, narrative, marketing, testimony, general",
        "user_intent": "string",
        "recommended_format": "string",
        "readiness": "ready | needs_story_edit | blocked",
        "target_duration": "required runtime string for ready source material, such as '8-12 minutes' or '60-90s'; null only when blocked",
        "target_word_count": "integer narration target for ready source material; null only when blocked",
        "audience": "string or null",
        "tone": "string or null",
        "route": "enhance_then_script | ask_user",
        "production_goal": "string",
        "selected_story": {
            "title": "optional selected discovery/source angle",
            "reason": "why this angle is strongest",
            "evidence_basis": ["claim ids, source ids, or evidence notes"],
            "uncertainty": ["limits or open questions"],
        },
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
        "reporting_cutoff": "required timestamp for news; null for non-news content",
        "evidence_summary": {
            "confirmed_claim_ids": ["string"],
            "disputed_claim_ids": ["string"],
            "unverified_claim_ids": ["string"],
            "open_questions": ["string"],
        },
    },
)


def run(context: DevelopmentChainContext, settings: PlanningSettings) -> StageResult:
    del context, settings
    return StageResult(
        stage="producer",
        summary="No local producer brief generated; external producer agent is expected.",
        data={},
    )
