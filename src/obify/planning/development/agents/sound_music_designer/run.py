from __future__ import annotations

from obify.core.settings import PlanningSettings
from obify.planning.development.agents.base import RoleSpec
from obify.planning.development.agents.common import artifact, scenes
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult


SPEC = RoleSpec(
    role="sound_music_designer",
    title="Sound & Music Designer",
    instructions=(
        "Assign scene ambience/SFX and production-level music arcs that support the Story Editor's emotional "
        "arc and the Scene Writer's locked beats. Tie SFX to scene action, keep music below voiceover, and "
        "respect production_constraints.budgets. SFX and music prompts must be self-contained for generation; "
        "do not use relational motif-recall wording that depends on previous scenes. "
        "If a motif recurs, restate the exact sound, instrumentation, texture, and emotional color."
    ),
    expected_data={
        "sfx": [{"scene_id": "string", "prompt": "string", "anchor": "string or null"}],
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
    emotional_arc = story_editor.get("emotional_arc") if isinstance(story_editor.get("emotional_arc"), list) else []
    sfx = []
    for index, scene in enumerate(items, start=1):
        cue = _sfx_prompt(str(scene.get("story_beat") or ""), str(scene.get("title") or ""))
        if cue:
            sfx.append(
                {
                    "scene_id": scene.get("id"),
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
    return StageResult(stage="sound_music_designer", summary="Designed SFX cues and music arcs.", data={"sfx": sfx, "music_arcs": music_arcs})


def _sfx_prompt(text: str, title: str = "") -> str | None:
    lowered = f"{title} {text}".lower()
    cues = {
        "door": "Soft door movement and room tone.",
        "water": "Subtle water ambience.",
        "fire": "Low fire crackle.",
        "crowd": "Distant crowd murmur.",
        "wind": "Soft wind ambience.",
        "night": "Sparse night ambience.",
        "widow": "Sparse ancient household ambience, cloth movement, dry room tone.",
        "sticks": "Brittle sticks lifted from dust with dry wind underneath.",
        "oil": "Small clay vessel handling and a faint oil pour.",
        "meal": "Dry flour shifting inside a clay jar.",
        "bread": "Quiet hand-prep and low hearth texture.",
        "breath": "Near-silent room tone with a delicate returning inhale.",
        "resurrection": "Restrained sacred silence, then subtle breath and cloth movement.",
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
        return "Quiet cinematic bed, restrained under voiceover, moving through: " + ", ".join(emotions[:8]) + "."
    return "Quiet cinematic bed, restrained and reflective."


def _music_purpose(emotional_arc: list) -> str:
    if emotional_arc:
        return "Carry the Story Editor's emotional arc across the production without overpowering narration."
    return "Carry the emotional bed across the production."
