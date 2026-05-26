from __future__ import annotations

from obify.core.settings import PlanningSettings
from obify.planning.development.agents.base import RoleSpec
from obify.planning.development.agents.common import scenes
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult

SPEC = RoleSpec(
    role="visual_director",
    title="Visual Director",
    instructions=(
        "Design concrete visual clips, prompts, continuity, framing, and transitions for each scene. "
        "Use only the supported enum values listed in production_constraints.visuals; do not invent natural-language "
        "transition or Ken Burns labels. Put descriptive camera behavior in the prompt or motion field, "
        "not in ken_burns or transition_in. Obey production_constraints.visuals exactly, "
        "especially allowed_clip_types, max_motion_clips, and max_visual_clips_per_scene."
        " For each clip, anchor_text should be an exact phrase from the scene voiceover whenever possible; "
        "put interpretive intent in visual_intent instead of anchor_text. Avoid asking image generation to render "
        "readable typography, quoted text, scripture text, or title cards inside still prompts; describe the visual "
        "background/object instead and put any needed text intent in visual_intent for renderer-controlled overlays. "
        "Visual prompts and intents must be self-contained; avoid relational motif-recall wording that depends on "
        "previous scenes. If a motif recurs, restate the exact visual elements."
    ),
    expected_data={
        "visuals": [
            {
                "scene_id": "string",
                "clips": [
                    {
                        "type": "still | motion",
                        "prompt": "string",
                        "motion": "string or null",
                        "anchor_text": "exact phrase from scene voiceover or null",
                        "visual_intent": "string or null",
                        "ken_burns": "one supported ken_burns value or null",
                        "fit": "cover|contain for still clips; loop|trim|stretch for motion clips",
                    }
                ],
                "transition_in": "one supported transition_in value or null",
            }
        ],
        "characters": [
            {
                "id": "string matching scene character ids exactly",
                "name": "string or null",
                "description": "string",
                "prompt": "reusable reference portrait prompt for characters.yaml",
                "visual_traits": "object",
                "lock_strength": "low|medium|high",
            }
        ],
    },
)


def run(context: DevelopmentChainContext, settings: PlanningSettings) -> StageResult:
    style = context.request.visual_style or "cinematic documentary realism"
    visuals = []
    for index, scene in enumerate(scenes(context), start=1):
        beat = str(scene.get("story_beat") or scene.get("voiceover") or scene.get("title") or "")
        visuals.append(
            {
                "scene_id": scene.get("id") or f"scene-{index:02d}",
                "clips": [
                    {
                        "type": "still",
                        "prompt": _visual_prompt(beat, style),
                        "anchor": _anchor(beat),
                        "ken_burns": "slow_zoom_in" if index == 1 else "subtle_zoom_in",
                        "fit": "cover",
                    }
                ],
                "transition_in": "fade" if index == 1 else "dissolve",
            }
        )
    return StageResult(stage="visual_director", summary=f"Assigned visuals for {len(visuals)} scene(s).", data={"visuals": visuals, "characters": []})


def _visual_prompt(beat: str, style: str) -> str:
    subject = beat.replace("\n", " ").strip()
    if len(subject) > 180:
        subject = subject[:177].rstrip() + "..."
    return f"{style}. Visualize this story beat with strong continuity and clear atmosphere: {subject}"


def _anchor(beat: str) -> str | None:
    words = beat.split()
    return " ".join(words[:6]) if words else None
