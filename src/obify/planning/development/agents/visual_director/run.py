from __future__ import annotations

from obify.core.settings import PlanningSettings
from obify.planning.development.agents.base import RoleSpec
from obify.planning.development.agents.common import scenes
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
    style = context.request.visual_style or "cinematic documentary realism"
    visuals = []
    scene_rows = scenes(context)
    character_designs = _character_designs(scene_rows)
    for index, scene in enumerate(scene_rows, start=1):
        scene_id = _scene_ref(str(scene.get("id") or f"scene_{index:02d}"))
        voiceover = str(scene.get("voiceover") or "")
        beat = str(scene.get("story_beat") or voiceover or scene.get("title") or "")
        character_ids = _scene_characters(scene)
        clip = {
            "id": _clip_id(scene_id, 1),
            "type": "still",
            "prompt": _visual_prompt(
                beat,
                style,
                clip_type="still",
                character_ids=character_ids,
            ),
            "anchor_text": _anchor(voiceover or beat),
            "visual_intent": _visual_intent(scene),
            "ken_burns": "slow_zoom_in" if index == 1 else "hold",
            "fit": "cover",
        }
        visuals.append(
            {
                "scene_id": scene_id,
                "clips": [clip],
                "transition_in": "fade" if index == 1 else "dissolve",
            }
        )
    return StageResult(
        stage="visual_director",
        summary=f"Assigned visuals for {len(visuals)} scene(s).",
        data={"visuals": visuals, "characters": character_designs},
    )


def _scene_ref(scene_id: str) -> str:
    normalized = scene_id.strip().replace("-", "_")
    parts = normalized.lower().split("_")
    if len(parts) == 2 and parts[0] in {"scene", "s"} and parts[1].isdigit():
        return f"scene_{int(parts[1]):02d}"
    if normalized.lower().startswith("scene") and normalized[5:].isdigit():
        return f"scene_{int(normalized[5:]):02d}"
    return normalized


def _clip_id(scene_id: str, index: int) -> str:
    return f"{_scene_ref(scene_id)}_clip_{index:02d}"


def _visual_prompt(
    beat: str,
    style: str,
    *,
    clip_type: str,
    character_ids: tuple[str, ...] = (),
) -> str:
    subject = _truncate(beat, 260)
    frame = (
        "source first frame for a cinematic video clip"
        if clip_type == "motion"
        else "cinematic still image"
    )
    character_context = _character_context(character_ids)
    return (
        f"{style}, {frame}. Visible subject and action: {subject}. "
        f"{character_context}"
        "Concrete environment with era-appropriate props and wardrobe, natural atmospheric lighting, "
        "clear focal hierarchy, expressive faces and hands where relevant, documentary realism, "
        "35mm lens feel, shallow depth of field, rich texture, no readable text, no captions, "
        "no title card, no watermark, provider-safe neutral depiction."
    )


def _visual_intent(scene: dict) -> str:
    purpose = str(scene.get("purpose") or scene.get("title") or "Support the scene voiceover.").strip()
    return f"Still clip built to make the scene's emotional and narrative focus visible: {_truncate(purpose, 180)}"


def _anchor(beat: str) -> str | None:
    words = beat.split()
    return " ".join(words[:8]) if words else None


def _scene_characters(scene: dict) -> tuple[str, ...]:
    raw = scene.get("characters")
    if not isinstance(raw, list):
        return ()
    seen: set[str] = set()
    characters: list[str] = []
    for item in raw:
        name = str(item).strip()
        if not name or name in seen:
            continue
        characters.append(name)
        seen.add(name)
    return tuple(characters)


def _character_context(character_ids: tuple[str, ...]) -> str:
    if not character_ids:
        return ""
    descriptions = "; ".join(_character_inline_description(character_id) for character_id in character_ids)
    visible = ", ".join(character_ids)
    return (
        f"Character continuity: visible named characters are {visible}. "
        f"Distinguish them clearly: {descriptions}. "
    )


def _character_inline_description(character_id: str) -> str:
    normalized = character_id.strip()
    return f"{normalized} has consistent face, age, wardrobe, social status, and cultural context across every scene"


def _character_designs(scene_rows: list[dict]) -> list[dict]:
    characters: dict[str, dict] = {}
    for scene in scene_rows:
        scene_title = str(scene.get("title") or scene.get("id") or "scene").strip()
        for character_id in _scene_characters(scene):
            item = characters.get(character_id)
            if item is None:
                item = {
                    "id": character_id,
                    "name": character_id,
                    "description": _character_inline_description(character_id),
                    "prompt": _character_reference_prompt(character_id),
                    "visual_traits": {
                        "continuity": "keep face, age, wardrobe, cultural context, and emotional bearing consistent",
                        "scene_context": [],
                    },
                    "lock_strength": "high",
                }
                characters[character_id] = item
            item["visual_traits"]["scene_context"].append(scene_title)
    for item in characters.values():
        item["visual_traits"]["scene_context"] = item["visual_traits"]["scene_context"][:4]
    return list(characters.values())


def _character_reference_prompt(character_id: str) -> str:
    return (
        f"Cinematic reference portrait for {character_id}. "
        f"{_character_inline_description(character_id)}. "
        "Neutral simple background, clear face, consistent wardrobe visible from chest upward, "
        "natural skin texture, documentary realism, no readable text, no watermark."
    )


def _truncate(value: str, limit: int) -> str:
    subject = " ".join(value.replace("\n", " ").split())
    if len(subject) > limit:
        return subject[: limit - 3].rstrip() + "..."
    return subject
