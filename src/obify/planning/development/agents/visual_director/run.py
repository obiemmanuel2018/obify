from __future__ import annotations

from obify.core.settings import PlanningSettings
from obify.planning.development.agents.base import RoleSpec
from obify.planning.development.agents.visual_director.constraints import constraints
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult


PROVIDER_POLICY_GUIDELINES = (
    "Keep generated visual prompts provider-safe. Avoid graphic violence, explicit injury, sexual content, "
    "and distressing depictions of children. When the story requires sensitive material, use symbolic or "
    "environmental shots that preserve the narrative meaning without depicting the restricted act directly. "
)

NEWS_GENERATED_VISUAL_GUIDELINES = (
    "For news, never publish a discovered URL directly or imply a generated visual is real footage. "
    "For generated news visuals, write prompts as high-quality photoreal editorial images, realistic b-roll frames, "
    "or documentary/photojournalistic stills, not cartoons, vector art, stylized drawings, generic concept art, "
    "or decorative illustrations. Generated news visuals should show concrete places, objects, evidence, processes, "
    "documents, markets, weather, technology, or other verifiable visual facts from the story without inventing "
    "unverified people or events. Do not use empty studio walls, blank newsroom sets, generic overlay plates, "
    "or vacant presenter spaces as a substitute for a story visual; for headline cards and editorial resets, "
    "anchor the background in concrete story-specific evidence such as the relevant product, document, market, "
    "location, map, chart surface, facility, or policy object while leaving clean negative space for overlays. "
    "Use a deliberately empty institutional space only when the narration is specifically about absence, "
    "silence, no comment, uncertainty, or missing confirmation. If a direct "
    "depiction would be unsafe, unsupported, or legally sensitive, use realistic neutral cutaway footage, archival-style "
    "b-roll, environmental details, or abstracted evidence shots while staying visibly photoreal/editorial. "
)


SPEC = RoleSpec(
    role="visual_director",
    title="Visual Director",
    instructions=(
        "Create generation-ready visual clips for each locked scene. Use the validated Presentation Director "
        "artifact as semantic layout guidance so generated assets suit the selected registered patterns. "
        "Follow production_constraints.visuals exactly for clip types, counts, transitions, Ken Burns values, "
        "fits, and motion limits. "
        "Treat each scene voiceover as a sequence of visual beats and cover the narration from beginning to end with "
        "anchored clips. Create a new clip when the narration introduces a distinct action, subject, object, setting, "
        "concept, contrast, consequence, change in time or scale, emotional turn, or reveal, or when the current image "
        "would otherwise remain on screen too long. Prefer concrete explanatory visuals when narration introduces an "
        "idea that can be shown; use symbolic visuals when a direct depiction is unsupported, unsafe, or visually weak. "
        "Do not add cuts merely to increase clip count. Reflective pauses, establishing moments, and climactic reveals "
        "may intentionally hold on one image. Avoid adjacent clips that repeat the same subject, composition, and purpose. "
        "For each clip, also choose directorial metadata using only production_constraints.visuals.directorial_metadata. "
        "Each prompt must be self-contained and name the visible subject, action, environment, period, lighting, "
        "mood, composition, and negative constraints: no readable text, captions, title cards, or watermarks. "
        "When a scene lists characters, name the visible characters exactly and include distinguishing continuity "
        "traits; if a listed character is not visible, say so in the prompt. "
        "For motion clips, keep prompt as the source frame and put camera path, subject movement, pacing, and "
        "continuity requirements in motion. Do not add cuts, subtitles, new story events, or renderer instructions. "
        "Use anchor_text for exact voiceover phrases and visual_intent only to explain why the clip exists. "
        "Do not change the Presentation Director's template family, style pack, patterns, or intensities. "
        + NEWS_GENERATED_VISUAL_GUIDELINES
        + "Follow editorial_policy.character_policy: "
        "when it is disabled, return characters=[] and do not invent anchors, reporters, officials, traders, "
        "executives, bystanders, narrator personas, or other character identities; when it is presenter_only, include "
        "only a locked recurring presenter/avatar explicitly configured by the channel or story. "
        + PROVIDER_POLICY_GUIDELINES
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
                        "anchor_text": "exact voiceover phrase where this visual beat begins, or null only when no voiceover exists",
                        "visual_intent": "short reason this clip supports the narration and differs from adjacent clips, or null",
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
    constraints_factory=constraints,
)


def run(context: DevelopmentChainContext, settings: PlanningSettings) -> StageResult:
    del context, settings
    return StageResult(
        stage="visual_director",
        summary="No local visuals generated; external visual director agent is expected.",
        data={"visuals": [], "characters": []},
    )
