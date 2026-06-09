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
        "Use canonical scene ids only: scene_01, scene_02, scene_03, and so on in narration order. "
        "Do not use beat-derived ids such as scene-b1, B1, scene_b1, or prose scene names. "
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
        "For each narrated scene, write voiceover as clean canonical narration with no provider tags, and write "
        "voiceover_tts as ElevenLabs v3-ready narration. voiceover_tts must preserve the same facts, words, and meaning "
        "as voiceover, but may add sparse vocal tags in square brackets, ellipses, punctuation, line breaks, and "
        "capitalization for performance. Use only auditory or vocal tags such as [thoughtful], [serious], [quiet], "
        "[whisper], [excited], [curious], [sighs], [exhales], [short pause], or [long pause]. Do not use visual, action, "
        "music, or sound-effect tags such as [standing], [grinning], [music], [gunshot], or [applause]. For news and "
        "explainer narration, keep tags restrained and clarity-first. "
        "Write each scene title as a renderer-ready on-screen headline: 3-8 words, specific to the scene's central idea, "
        "plain title case or sentence case, and strong enough to sit alone in a lower-third. Do not use generic labels or "
        "prefixes such as News Brief, The Headline, Visual Montage, Scene 01, Opening, Update, Verified Update, Latest, "
        "Source, Fact Check, Chapter, or Act unless that exact word is the actual subject. Do not use colons as a label "
        "pattern; prefer titles like 'Control Follows the Company' or 'The Buyer Test Expands'. "
        "Assume the renderer will show only one main headline, one short supporting line, and at most one brief highlight; "
        "do not write scene titles that depend on extra labels, multiple stacked callouts, footnotes, or source boxes. "
        "Keep the title compatible with a visual-first screen where the generated image or motion remains the main surface. "
        "Choose presentation_profile per scene when the episode benefits from a specialized renderer: news for general "
        "reported updates, finance for markets, macroeconomics, business numbers, rates, inflation, earnings, and policy "
        "economics, tech_review for product or technology analysis, education for explainers and teaching segments, sports "
        "for sports analysis, documentary for evidence-led long-form, and storytelling for narrative/emotional sequences. "
        "If the whole episode is one profile, repeat that profile on every scene instead of mixing casually. "
        "Optionally provide supporting_line and one highlight only when they add new screen value; keep supporting_line under "
        "8 words and highlight under 14 words. Do not repeat the title in either field. "
        "The first scene must be a concise cold hook that catches attention before any channel branding. "
        "When channel opening config enables channel_announcement, write data.channel_announcement.voiceover as "
        "one natural sentence that mentions the channel name and frames the episode subject; do not include that "
        "announcement as a numbered scene. "
        "For reported content, write news narration rather than character drama; copy supporting claim_ids, source_ids, and quote_ids from locked editorial beats onto each scene "
        "that states consequential facts; do not invent identifiers. If a scene uses quotation marks in voiceover, it must include valid quote_ids copied from the locked beat or research dossier. "
        "When no valid quote_ids are available, paraphrase quoted phrases and remove quotation marks, including branded terms, slogans, and executive wording. "
        "Follow editorial_policy.character_policy: when it is disabled, every scene must return characters=[]."
    ),
    expected_data={
        "channel_announcement": {
            "voiceover": "one natural sentence, or null when channel announcement is disabled",
        },
        "scenes": [
            {
                "id": "canonical scene id such as scene_01, scene_02, scene_03",
                "title": "string; renderer-ready headline, 3-8 words, one idea only, no generic prefixes or labels",
                "presentation_profile": "news|documentary|storytelling|finance|tech_review|education|sports",
                "supporting_line": "optional string under 8 words; not a repeat of title",
                "highlight": "optional string under 14 words; one useful number, fact, phrase, location, or quote fragment",
                "highlight_kind": "optional callout|quote|number|location|fact",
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
                "voiceover_tts": "ElevenLabs v3-ready narration preserving voiceover meaning, or null when no voiceover",
                "word_count_target": "integer or null",
                "production_priority": {
                    "motion": "integer 0-10; scene-level value for motion budget survival",
                    "video": "integer 0-10; scene-level value for video budget survival",
                    "music": "integer 0-10; scene-level value for music budget survival",
                    "sfx": "integer 0-10; scene-level value for sfx budget survival",
                    "reason": "short explanation of the production priority scores",
                },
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
