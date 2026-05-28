from __future__ import annotations

from obify.core.settings import PlanningSettings
from obify.planning.development.agents.base import RoleSpec
from obify.planning.development.agents.common import artifact, scenes
from obify.planning.development.pipeline.context import (
    DevelopmentChainContext,
    StageResult,
)

SPEC = RoleSpec(
    role="sound_music_designer",
    title="Sound & Music Designer",
    instructions=(
        "Create generation-ready ambience/SFX cues and music arcs from the Story Editor's emotional arc, "
        "audio_potential, and the Scene Writer's locked scenes. Respect production_constraints.budgets. "
        "SFX must be motivated by visible action, environment, silence, or a clear narration anchor; prompts must "
        "specify source, distance, texture, intensity, and acoustic space. "
        "Use visual clip ids for SFX timing, never bare scene ids. If no exact clip is known, reference that scene's "
        "first clip, such as scene_01_clip_01. "
        "Music should be restrained under narration with a clear emotional role, instrumentation, tempo/pace, "
        "dynamic contour, mix position, and exclusions. Avoid trailer hits, busy percussion, pop vocals, and effects "
        "that draw attention away from the story. "
        "Put gain, ducking, fades, role, and priority in mix objects. Prompts must be self-contained; if a motif "
        "recurs, restate the exact sound instead of relying on previous cues."
    ),
    expected_data={
        "sfx": [
            {
                "id": "string",
                "start_clip_id": "visual clip id such as scene_01_clip_01, not a bare scene id",
                "end_clip_id": "visual clip id such as scene_01_clip_01, or null",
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
                "start_scene_id": "string",
                "end_scene_id": "string",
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
)


def run(context: DevelopmentChainContext, settings: PlanningSettings) -> StageResult:
    items = scenes(context)
    story_editor = artifact(context, "story_editor")
    emotional_arc = (
        story_editor.get("emotional_arc")
        if isinstance(story_editor.get("emotional_arc"), list)
        else []
    )
    audio_potential_by_beat = _audio_potential_by_beat(story_editor)
    sfx_limit = _sfx_limit(settings)
    sfx = []
    for index, scene in enumerate(items, start=1):
        if sfx_limit is not None and len(sfx) >= sfx_limit:
            break
        beat_audio_potential = audio_potential_by_beat.get(str(scene.get("source_beat_id") or ""))
        cue = _sfx_prompt(
            " ".join(
                str(value or "")
                for value in (
                    scene.get("story_beat"),
                    scene.get("purpose"),
                    beat_audio_potential,
                )
            ),
            str(scene.get("title") or ""),
        )
        if cue:
            sfx.append(
                {
                    "id": f"sfx-{len(sfx) + 1:02d}",
                    "start_clip_id": f"{str(scene.get('id')).replace('-', '_')}_clip_01",
                    "prompt": cue,
                    "anchor": scene.get("source_anchor") or scene.get("title"),
                    "mix": {
                        "role": "ambient",
                        "base_gain_db": -12.0,
                        "duck_under_voiceover": True,
                        "ducked_gain_db": -26.0,
                        "fade_in_sec": 0.5,
                        "fade_out_sec": 1.0,
                        "priority": "background",
                    },
                }
            )
    music_arcs = []
    if items and settings.development.budgets.music_tracks.count != 0:
        music_arcs.append(
            {
                "id": "music-arc-01",
                "start_scene_id": items[0].get("id"),
                "end_scene_id": items[-1].get("id"),
                "prompt": _music_prompt(emotional_arc),
                "purpose": _music_purpose(emotional_arc),
                "duck_under_voiceover": True,
                "mix": {
                    "role": "score",
                    "base_gain_db": -8.0,
                    "duck_under_voiceover": True,
                    "ducked_gain_db": -22.0,
                    "fade_in_sec": 1.5,
                    "fade_out_sec": 2.0,
                    "priority": "background",
                },
            }
        )
    return StageResult(
        stage="sound_music_designer",
        summary="Designed SFX cues and music arcs.",
        data={"sfx": sfx, "music_arcs": music_arcs},
    )


def _sfx_prompt(text: str, title: str = "") -> str | None:
    lowered = f"{title} {text}".lower()
    cues = {
        "door": "Close soft wooden door movement in a quiet room, gentle hinge detail, warm interior tone, restrained under voiceover.",
        "water": "Subtle water ambience at medium distance, small ripples and clay cup handling, clean natural texture under narration.",
        "fire": "Low hearth fire crackle, soft ember shifts, warm room tone, intimate and controlled beneath voiceover.",
        "crowd": "Distant crowd murmur with softened edges, no distinct words, wide exterior space, low intensity under narration.",
        "wind": "Soft dry wind moving through open space, light dust texture, distant and cinematic, never overpowering voiceover.",
        "night": "Sparse night ambience, low air tone, faint distant insects, near-silence shaped for tension beneath narration.",
        "sticks": "Brittle sticks lifted from dust, dry scrape and small hand movement, soft wind bed underneath, close but restrained.",
        "oil": "Small clay vessel handling and faint oil pour, rounded ceramic texture, quiet miracle-like detail under voiceover.",
        "meal": "Dry flour shifting inside a clay jar, soft granular movement, close domestic texture, minimal room tone.",
        "bread": "Quiet hand-prep of flatbread, low hearth texture, cloth and palm movement, warm intimate detail beneath narration.",
        "breath": "Near-silent room tone with a delicate returning inhale, intimate close perspective, emotional but not theatrical.",
    }
    for key, value in cues.items():
        if key in lowered:
            return value
    return None


def _audio_potential_by_beat(story_editor: dict) -> dict[str, str]:
    value = story_editor.get("narrative_beats")
    if not isinstance(value, list):
        return {}
    mapped: dict[str, str] = {}
    for beat in value:
        if not isinstance(beat, dict):
            continue
        beat_id = str(beat.get("id") or "").strip()
        audio_potential = str(beat.get("audio_potential") or "").strip()
        if beat_id and audio_potential:
            mapped[beat_id] = audio_potential
    return mapped


def _sfx_limit(settings: PlanningSettings) -> int | None:
    budget = settings.development.budgets.sfx_cues
    if budget.mode in {"max", "exact"}:
        return max(0, budget.count)
    return None


def _music_prompt(emotional_arc: list) -> str:
    emotions = [
        str(item.get("emotion"))
        for item in emotional_arc
        if isinstance(item, dict) and item.get("emotion")
    ]
    if emotions:
        return (
            "Classic cinematic underscore, restrained under voiceover, warm low strings, sparse piano, soft sustained choir pad, "
            "slow memorable motif, intimate dynamic arc, no vocals, no trailer hits, no busy percussion, moving through: "
            + ", ".join(emotions[:8])
            + "."
        )
    return (
        "Classic cinematic underscore, restrained and reflective under voiceover, warm low strings, sparse piano, "
        "soft sustained texture, slow memorable motif, gentle dynamic rise and release, no vocals, no trailer hits."
    )


def _music_purpose(emotional_arc: list) -> str:
    if emotional_arc:
        return "Carry the Story Editor's emotional arc with a memorable classic motif while staying beneath narration."
    return "Create a restrained classic emotional bed that makes the story linger without overpowering narration."
