from __future__ import annotations

from obify.core.settings import PlanningSettings
from obify.planning.development.agents.base import RoleSpec
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult

PROVIDER_POLICY_GUIDELINES = (
    "For death, famine, grief, illness, or distressing depictions of children, prefer restrained, non-exploitative "
    "visual language, symbolic or environmental shots, obscured faces where appropriate, and no gore or sensationalized "
    "suffering."
)

SPEC = RoleSpec(
    role="visual_director",
    title="Visual Director",
    instructions=(
        "Create generation-ready visual clips for each locked scene. "
        f"{PROVIDER_POLICY_GUIDELINES} "
        "Follow production_constraints.visuals exactly for clip types, counts, transitions, Ken Burns values, "
        "fits, and motion limits. Use multiple anchored clips when narration contains distinct actions, objects, "
        "settings, emotional turns, or reveals, so no single still carries too much voiceover. "
        "For each clip, also choose directorial metadata using only production_constraints.visuals.directorial_metadata. "
        "Each prompt must be self-contained and name the visible subject, action, environment, period, lighting, "
        "mood, composition, and negative constraints: no readable text, captions, title cards, or watermarks. "
        "When a scene lists characters, name the visible characters exactly and include distinguishing continuity "
        "traits; if a listed character is not visible, say so in the prompt. "
        "For motion clips, keep prompt as the source frame and put camera path, subject movement, pacing, and "
        "continuity requirements in motion. Do not add cuts, subtitles, new story events, or renderer instructions. "
        "Use anchor_text for exact voiceover phrases and visual_intent only to explain why the clip exists."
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
                        "shot_type": "one supported directorial_metadata.shot_type value or null",
                        "edit": {
                            "emphasis": "one supported directorial_metadata.edit.emphasis value",
                            "hold_after_sec": "number >= 0",
                            "silence_after_sec": "number >= 0",
                            "cut_style": "one supported directorial_metadata.edit.cut_style value",
                        },
                        "camera": {
                            "move": "one supported directorial_metadata.camera.move value",
                            "intensity": "one supported directorial_metadata.camera.intensity value",
                            "anchor": "one supported directorial_metadata.camera.anchor value",
                            "settle_last_sec": "number >= 0 or null",
                        },
                        "grade": {
                            "temperature": "one supported directorial_metadata.grade.temperature value",
                            "contrast": "one supported directorial_metadata.grade.contrast value",
                            "saturation": "one supported directorial_metadata.grade.saturation value",
                            "vignette": "one supported directorial_metadata.grade.vignette value",
                            "grain": "one supported directorial_metadata.grade.grain value",
                        },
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
    del context, settings
    return StageResult(
        stage="visual_director",
        summary="No local visuals generated; external visual director agent is expected.",
        data={"visuals": [], "characters": []},
    )
