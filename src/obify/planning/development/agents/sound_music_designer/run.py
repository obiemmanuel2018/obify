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
        "Assign scene ambience/SFX and production-level music arcs that support the Story Editor's emotional "
        "arc and the Scene Writer's locked beats. Tie SFX to scene action, keep music below voiceover, and "
        "respect production_constraints.budgets. SFX and music prompts must be self-contained for generation; "
        "do not use relational motif-recall wording that depends on previous scenes. "
        "SFX timing references must use visual clip ids, not bare scene ids. Use start_clip_id/end_clip_id values "
        "like scene_01_clip_01; if the cue covers the whole scene or no exact clip is known, use that scene's "
        "first clip id such as scene_01_clip_01, never scene_01 by itself. "
        "Design the sound like a classic film score: memorable, emotionally precise, elegant, and never busy. "
        "Music should give the video a recognizable emotional signature through a small motif, restrained "
        "orchestration, clear harmonic color, and a beginning-to-end arc that makes the story linger after viewing. "
        "Prefer timeless acoustic palettes unless the locked story asks for another world: warm strings, low piano, "
        "subtle choir or breath tones, hand percussion, bowed textures, sustained drones, and sparse solo instruments. "
        "Avoid generic trailer rises, over-compressed impacts, pop-song vocals, distracting melodies under narration, "
        "and effects that announce themselves instead of serving the scene. "
        "SFX should feel motivated by visible action and environment: room tone, cloth, breath, footsteps, vessels, "
        "wind, fire, water, crowd distance, and silence should be placed with intention and mixed as cinematic detail. "
        "Use silence and near-silence as deliberate emotional tools when they make the moment more unforgettable. "
        "Each SFX prompt must specify source, distance, texture, intensity, space, and how it sits under voiceover. "
        "Each music prompt must specify instrumentation, tempo/pace, emotional color, dynamic contour, mix position, "
        "voiceover ducking, and what not to include. "
        "If a motif recurs, restate the exact sound, instrumentation, texture, and emotional color."
    ),
    expected_data={
        "sfx": [
            {
                "id": "string",
                "start_clip_id": "visual clip id such as scene_01_clip_01, not a bare scene id",
                "end_clip_id": "visual clip id such as scene_01_clip_01, or null",
                "prompt": "string",
                "anchor": "string or null",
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
    sfx = []
    for index, scene in enumerate(items, start=1):
        cue = _sfx_prompt(
            str(scene.get("story_beat") or ""), str(scene.get("title") or "")
        )
        if cue:
            sfx.append(
                {
                    "id": f"sfx-{len(sfx) + 1:02d}",
                    "start_clip_id": f"{str(scene.get('id')).replace('-', '_')}_clip_01",
                    "prompt": cue,
                    "anchor": scene.get("source_anchor") or scene.get("title"),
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
        "widow": "Sparse ancient household ambience, linen cloth movement, dry room tone, fragile breath detail, intimate and low in the mix.",
        "sticks": "Brittle sticks lifted from dust, dry scrape and small hand movement, soft wind bed underneath, close but restrained.",
        "oil": "Small clay vessel handling and faint oil pour, rounded ceramic texture, quiet miracle-like detail under voiceover.",
        "meal": "Dry flour shifting inside a clay jar, soft granular movement, close domestic texture, minimal room tone.",
        "bread": "Quiet hand-prep of flatbread, low hearth texture, cloth and palm movement, warm intimate detail beneath narration.",
        "breath": "Near-silent room tone with a delicate returning inhale, intimate close perspective, emotional but not theatrical.",
        "resurrection": "Restrained sacred silence opening into subtle breath and cloth movement, no impact hit, reverent and unforgettable.",
    }
    for key, value in cues.items():
        if key in lowered:
            return value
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
