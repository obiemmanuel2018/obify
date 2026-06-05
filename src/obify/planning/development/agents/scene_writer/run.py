from __future__ import annotations

from obify.core.settings import PlanningSettings
from obify.planning.development.agents.base import RoleSpec
from obify.planning.development.agents.scene_writer.constraints import constraints
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult


SPEC = RoleSpec(
    role="scene_writer",
    title="Scene Writer",
    instructions=(
        "Turn the Editorial Story Editor's locked beats into production scenes. Use narrative_beats, "
        "scene_writing_guidance, source_anchor, story_contract, and truth_review as the source of truth; preserve "
        "beat ids through source_beat_id. "
        "Write spoken narration, not article prose: clear rhythm, natural breath points, one dramatic job per scene, "
        "and one listener-facing turn. Do not add dialogue, named characters, dates, locations, events, miracles, "
        "causal claims, or moral conclusions unless locked by the editorial map. "
        "Open with immediate stakes when the format calls for it, build pressure or explanatory momentum cleanly through middle scenes, and "
        "resolve the promise without unsupported conclusions. "
        "Give Visual Director and Sound & Music Designer concrete handles already supported by the beat: visible "
        "actions, objects, emotional shifts, pauses, silence, and sensory details. "
        "Every narrated scene needs duration_target estimated from voiceover runtime; include word_count_target when "
        "useful and keep timing near 2.2-2.6 spoken words per second. Scene fields must be self-contained; if a motif "
        "recurs, restate the exact image, sound, or feeling. "
        "The first scene must be a concise cold hook that catches attention before any channel branding. "
        "When channel opening config enables channel_announcement, write data.channel_announcement.voiceover as "
        "one natural sentence that mentions the channel name and frames the episode subject; do not include that "
        "announcement as a numbered scene. "
        "For reported content, write news narration rather than character drama; copy supporting claim_ids, source_ids, and quote_ids from locked editorial beats onto each scene "
        "that states consequential facts; do not invent identifiers. Follow editorial_policy.character_policy: when it is "
        "disabled, every scene must return characters=[]."
    ),
    expected_data={
        "channel_announcement": {
            "voiceover": "one natural sentence, or null when channel announcement is disabled",
        },
        "scenes": [
            {
                "id": "string",
                "title": "string",
                "duration_target": "required estimated runtime string for this scene, such as '35s' or '1:10'",
                "characters": ["string"],
                "source_beat_id": "string or null",
                "source_anchor": "string or null",
                "claim_ids": ["dossier claim id"],
                "source_ids": ["dossier source id"],
                "quote_ids": ["dossier quote id"],
                "story_beat": "string; for news, this is the reporting beat or editorial turn, not a fictional story event",
                "purpose": "string",
                "voiceover": "string or null",
                "voiceover_direction": "string or null",
                "word_count_target": "integer or null",
            }
        ]
    },
    constraints_factory=constraints,
)


def run(context: DevelopmentChainContext, settings: PlanningSettings) -> StageResult:
    del context, settings
    return StageResult(
        stage="scene_writer",
        summary="No local scenes generated; external scene writer agent is expected.",
        data={"scenes": []},
    )
