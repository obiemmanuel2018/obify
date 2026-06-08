from __future__ import annotations

from obify.core.settings import PlanningSettings
from obify.planning.development.agents.base import RoleSpec
from obify.planning.development.agents.visual_director.constraints import (
    constraints,
    contextual_constraints,
)
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult


PROVIDER_POLICY_GUIDELINES = (
    "Keep generated visual prompts provider-safe. Avoid graphic violence, explicit injury, sexual content, "
    "and distressing depictions of children. When the story requires sensitive material, use symbolic or "
    "environmental shots that preserve the narrative meaning without depicting the restricted act directly. "
)

BASE_VISUAL_DIRECTOR_INSTRUCTIONS = (
    "Create generation-ready visual clips for each locked scene. "
    "Design the highest-quality narration-led visual beat plan first, then use production_constraints.media_strategy "
    "to choose which beats deserve motion or video. "
    "For every beat, choose the media path in this order: approved source media when available and publishable, "
    "generated still, still-to-motion, generated video, then renderer overlay support. "
    "Keep type as the selected/budgeted operational media type, but use ideal_media_type, fallback_media_type, "
    "selection_reason, and cost_priority to preserve the creative decision and cost tradeoff. "
    "Follow production_constraints.visuals for allowed clip types, transitions, Ken Burns values, fits, and metadata. "
    "Use production_constraints.visuals.visual_beat_pacing as the timing contract for each profile. "
    "Start every scene with one strong hero clip, then add distinct visual beats when the narration reaches a new "
    "subject, evidence item, location, time period, process step, consequence, contrast, or reveal. "
    "Do not let a long scene sit on one still unless the scene is short or the visual is a chart, document, map, "
    "or key evidence image that needs a readable hold. Avoid adjacent clips that repeat the same subject, "
    "composition, and purpose. "
    "Prefer concrete explanatory visuals when narration introduces an idea that can be shown; use symbolic visuals "
    "only when direct depiction is unsupported, unsafe, or visually weak. "
    "For each clip, also choose directorial metadata using only production_constraints.visuals.directorial_metadata. "
    "Each prompt must be self-contained and name the visible subject, action, environment, period, lighting, "
    "mood, and composition. Generated images and motion must be visual-only scene media: never bake in headlines, "
    "captions, lower-thirds, score bugs, UI panels, data labels, title cards, subtitles, watermarks, logos, or readable text. "
    "Leave natural negative space for Remotion overlays, but do not describe renderer components or on-screen text in the prompt. "
    "When a scene lists characters, name the visible characters exactly and include distinguishing continuity "
    "traits; if a listed character is not visible, say so in the prompt. "
    "For motion clips, keep prompt as the source/keyframe image and put camera path, subject movement, pacing, and "
    "continuity requirements in motion. For video clips, keep prompt as the shot/keyframe description and put camera "
    "movement, subject action, timing, and environmental motion in motion. Do not add cuts, subtitles, new story "
    "events, or renderer instructions. "
    "Use anchor_text for exact voiceover phrases and visual_intent only to explain why the clip exists. "
    "Set priority to high, medium, or low according to story value. Set media_preference to still, motion, video, "
    "or any so later production steps can preserve quality while managing cost. "
    "If ideal_media_type differs from type, explain the downgrade or fallback in selection_reason. "
)


CHARACTER_POLICY_GUIDELINES = (
    "Follow editorial_policy.character_policy: "
    "when it is disabled, return characters=[] and do not invent anchors, reporters, officials, traders, "
    "executives, bystanders, narrator personas, or other character identities; when it is presenter_only, include "
    "only a locked recurring presenter/avatar explicitly configured by the channel or story. "
)


VISUAL_DIRECTOR_INSTRUCTIONS = (
    BASE_VISUAL_DIRECTOR_INSTRUCTIONS + CHARACTER_POLICY_GUIDELINES + PROVIDER_POLICY_GUIDELINES
)


SPEC = RoleSpec(
    role="visual_director",
    title="Visual Director",
    instructions=VISUAL_DIRECTOR_INSTRUCTIONS,
    expected_data={
        "visuals": [
            {
                "scene_id": "string",
                "clips": [
                    {
                        "type": "still | motion | video",
                        "prompt": "string",
                        "motion": "string or null",
                        "anchor_text": "exact voiceover phrase where this visual beat begins, or null only when no voiceover exists",
                        "visual_intent": "short reason this clip supports this timed visual beat and differs from adjacent clips, or null",
                        "priority": "high|medium|low",
                        "media_preference": "still|motion|video|any",
                        "ideal_media_type": "still|motion|video|source",
                        "selection_reason": "short reason this selected media type is the right production choice",
                        "fallback_media_type": "still|motion|video|source or null",
                        "cost_priority": "high|medium|low",
                        "ken_burns": "one supported ken_burns value or null",
                        "fit": "cover|contain for still clips; loop|trim|stretch for motion/video clips",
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
    constraints_factory=constraints,
    contextual_constraints_factory=contextual_constraints,
)


def run(context: DevelopmentChainContext, settings: PlanningSettings) -> StageResult:
    del context, settings
    return StageResult(
        stage="visual_director",
        summary="No local visuals generated; external visual director agent is expected.",
        data={"visuals": [], "characters": []},
    )
