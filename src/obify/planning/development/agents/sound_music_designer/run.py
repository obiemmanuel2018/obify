from __future__ import annotations

from obify.planning.development.agents.base import RoleSpec
from obify.planning.development.agents.sound_music_designer.constraints import constraints
from obify.core.settings import PlanningSettings
from obify.planning.development.pipeline.context import (
    DevelopmentChainContext,
    StageResult,
)

SPEC = RoleSpec(
    role="sound_music_designer",
    title="Sound & Music Designer",
    instructions=(
        "Create generation-ready ambience/SFX cues and music arcs from the Editorial Story Editor's beat progression, "
        "audio_potential, and the Scene Writer's locked scenes. Use production_constraints.audio_strategy as "
        "quality/cost guidance with hard maximum counts: null means uncapped, 0 means produce none, and a positive "
        "integer means produce at most that many. "
        "Use ambience for continuous location beds and SFX for discrete motivated actions. "
        "Ambience and SFX prompts must specify source, distance, texture, intensity, and acoustic space. "
        "Use canonical scene ids and visual clip ids exactly as supplied by the locked Scene Writer and Visual Director. "
        "Canonical scene ids must look like scene_01, scene_02, scene_03; canonical clip ids must look like "
        "scene_01_clip_01, scene_01_clip_02. Do not use beat ids, titles, scene-b1, B1, or bare numbers. "
        "Use visual clip ids for SFX timing, never bare scene ids. If no exact clip is known, reference that scene's "
        "first clip, such as scene_01_clip_01. "
        "Music should be restrained under narration with a clear emotional role, instrumentation, tempo/pace, "
        "dynamic contour, mix position, and exclusions. Avoid trailer hits, busy percussion, pop vocals, and effects "
        "that draw attention away from the source material. For news, keep music and effects editorial, restrained, "
        "and proportional to the verified facts; do not exaggerate stakes beyond the reporting. "
        "Put gain, ducking, fades, role, and priority in mix objects. Prompts must be self-contained; if a motif "
        "recurs, restate the exact sound instead of relying on previous cues."
    ),
    expected_data={
        "ambience": [
            {
                "id": "string",
                "start_scene_id": "canonical scene id such as scene_01",
                "end_scene_id": "canonical scene id or null",
                "starts_before_scene_sec": "number >= 0",
                "ends_after_scene_sec": "number >= 0",
                "prompt": "string",
                "mix": {
                    "role": "ambience",
                    "base_gain_db": "number",
                    "duck_under_voiceover": "boolean",
                    "ducked_gain_db": "number or null",
                    "fade_in_sec": "number",
                    "fade_out_sec": "number",
                    "priority": "background|foreground",
                },
            }
        ],
        "sfx": [
            {
                "id": "string",
                "start_clip_id": "canonical visual clip id such as scene_01_clip_01, not a bare scene id",
                "end_clip_id": "canonical visual clip id such as scene_01_clip_01, or null",
                "prompt": "string",
                "anchor": "string or null",
                "mix": {
                    "role": "ambient|foley|foreground|transition|hit",
                    "base_gain_db": "number",
                    "duck_under_voiceover": "boolean",
                    "ducked_gain_db": "number or null",
                    "fade_in_sec": "number",
                    "fade_out_sec": "number",
                    "priority": "background|foreground",
                },
            }
        ],
        "music_arcs": [
            {
                "id": "string",
                "start_scene_id": "canonical scene id such as scene_01",
                "end_scene_id": "canonical scene id such as scene_02",
                "prompt": "string",
                "purpose": "string or null",
                "duck_under_voiceover": "boolean",
                "mix": {
                    "role": "score|music",
                    "base_gain_db": "number",
                    "duck_under_voiceover": "boolean",
                    "ducked_gain_db": "number or null",
                    "fade_in_sec": "number",
                    "fade_out_sec": "number",
                    "priority": "background|foreground",
                },
            }
        ],
    },
    constraints_factory=constraints,
)


def run(context: DevelopmentChainContext, settings: PlanningSettings) -> StageResult:
    del context, settings
    return StageResult(
        stage="sound_music_designer",
        summary="No local sound design generated; external sound agent is expected.",
        data={"ambience": [], "sfx": [], "music_arcs": []},
    )
