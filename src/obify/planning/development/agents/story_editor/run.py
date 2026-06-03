from __future__ import annotations

from obify.core.settings import PlanningSettings
from obify.planning.development.agents.base import RoleSpec
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult


SPEC = RoleSpec(
    role="story_editor",
    title="Story Editor",
    instructions=(
        "Create the locked editorial map for downstream agents; do not write the final video script. "
        "Do not rewrite or summarize the source story. Keep each beat concise and production-relevant. "
        "Use the Producer brief and source material to define the central promise, viewer question, truth boundaries, "
        "and scene-ready narrative beats. Preserve source-bound names, sequence, claims, theology, history, and "
        "user-supplied meaning exactly; separate interpretation from fact. "
        "Each narrative beat must state what changes, why it matters, the emotional state, what must be preserved, "
        "and the visual/audio potential available to Scene Writer, Visual Director, and Sound & Music Designer. "
        "Use allowed_inference only for pacing, atmosphere, emphasis, implied emotion, or scene order when the source "
        "supports it. Use must_not_invent for unsupported dialogue, new named characters, new miracles/events, causal "
        "claims, dates, locations, or moral conclusions. "
        "Tie emotional_arc directly to narrative beat ids; it should clarify progression and intensity, not create a "
        "second outline. Scene writing guidance should define target scene count, voiceover posture, emphasis, and "
        "avoid-list clearly enough that later agents do not reinterpret the raw story."
    ),
    expected_data={
        "core_promise": "string",
        "narrative_beats": [
            {
                "id": "stable beat id such as beat_01",
                "title": "string",
                "summary": "string",
                "source_anchor": "string",
                "emotional_state": "string",
                "must_preserve": ["string"],
                "visual_potential": "string",
                "audio_potential": "string",
                "claim_ids": ["dossier claim id"],
                "source_ids": ["dossier source id"],
            }
        ],
        "emotional_arc": [
            {
                "beat_id": "string",
                "emotion": "string",
                "intensity": "1-10 integer",
                "purpose": "string",
            }
        ],
        "story_contract": {
            "must_preserve": ["string"],
            "allowed_inference": ["string"],
            "must_not_invent": ["string"],
        },
        "truth_review": {
            "verified_source_claims": ["string"],
            "interpretive_framing": ["string"],
            "unsupported_or_risky_claims": ["string"],
        },
        "scene_writing_guidance": {
            "recommended_scene_count": "integer or string range",
            "target_duration": "string or null",
            "target_word_count": "integer or null",
            "voiceover_style": "string",
            "emphasize": ["string"],
            "avoid": ["string"],
        },
        "editorial_contract": {
            "reporting_cutoff": "timestamp or null",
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
        stage="story_editor",
        summary="No local story edit generated; external story editor agent is expected.",
        data={},
    )
