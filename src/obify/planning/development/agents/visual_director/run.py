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
        "especially allowed_clip_types, max_motion_clips, and max_visual_clips_per_scene. "
        "Prompt quality is critical: each clip prompt must be a production-ready generation prompt, not a summary. "
        "For still clips, write one self-contained image prompt that names the visible subject, action or pose, "
        "environment, time period, lighting, mood, composition, camera distance, lens feel, texture, and negative "
        "constraints such as no readable text, no captions, no watermarks. Still prompts may describe the desired "
        "frame and atmosphere, but any playback movement belongs only in ken_burns using a supported value. "
        "For motion clips, write prompt as the source/first-frame visual prompt, then write motion as a separate "
        "video direction containing camera path, subject movement, pacing, duration feel, and what must remain "
        "stable for continuity. Motion prompts must not ask for cuts, scene changes, subtitles, title cards, "
        "or new story events beyond the locked scene. "
        "Choose motion only for scenes where movement materially improves emotion, revelation, travel, gesture, "
        "weather, light, or attention; otherwise use a strong still with Ken Burns. "
        "Every prompt must be specific enough for an image or video model to produce the clip without reading "
        "the story, previous scenes, or notes. "
        "Use visual_intent to explain why the clip exists; do not put renderer instructions there. "
        "Every clip must include a stable id derived from the scene id and clip number, using the format "
        "scene_01_clip_01, scene_01_clip_02, etc. Use the same normalized scene prefix as scene_id, with "
        "underscores and two-digit numbers. These clip ids are used by SFX timing and downstream asset generation. "
        "For each clip, anchor_text should be an exact phrase from the scene voiceover whenever possible; "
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
                        "id": "stable clip id such as scene_01_clip_01",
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
    motion_scene_ids = _motion_scene_ids(context, settings)
    for index, scene in enumerate(scenes(context), start=1):
        scene_id = _scene_ref(str(scene.get("id") or f"scene_{index:02d}"))
        voiceover = str(scene.get("voiceover") or "")
        beat = str(scene.get("story_beat") or voiceover or scene.get("title") or "")
        anchor = _anchor(voiceover or beat)
        clip_type = "motion" if scene_id in motion_scene_ids else "still"
        clip = {
            "id": _clip_id(scene_id, 1),
            "type": clip_type,
            "prompt": _visual_prompt(beat, style, clip_type=clip_type),
            "anchor_text": anchor,
            "visual_intent": _visual_intent(scene, clip_type),
            "ken_burns": None if clip_type == "motion" else ("slow_zoom_in" if index == 1 else "subtle_zoom_in"),
            "fit": "loop" if clip_type == "motion" else "cover",
        }
        if clip_type == "motion":
            clip["motion"] = _motion_prompt(beat)
        visuals.append(
            {
                "scene_id": scene_id,
                "clips": [clip],
                "transition_in": "fade" if index == 1 else "dissolve",
            }
        )
    return StageResult(stage="visual_director", summary=f"Assigned visuals for {len(visuals)} scene(s).", data={"visuals": visuals, "characters": []})


def _motion_scene_ids(context: DevelopmentChainContext, settings: PlanningSettings) -> set[str]:
    budget = settings.development.budgets.motion_scenes
    if budget.mode == "max" and budget.count <= 0:
        return set()
    if budget.mode not in {"max", "exact"} or budget.count <= 0:
        return set()
    ranked = sorted(
        enumerate(scenes(context), start=1),
        key=lambda item: (_motion_score(item[1]), -item[0]),
        reverse=True,
    )
    return {
        _scene_ref(str(scene.get("id") or f"scene_{index:02d}"))
        for index, scene in ranked[: budget.count]
    }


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


def _motion_score(scene: dict) -> int:
    text = " ".join(
        str(scene.get(key) or "")
        for key in ("story_beat", "voiceover", "purpose", "title")
    ).lower()
    keywords = (
        "walk",
        "run",
        "turn",
        "move",
        "lift",
        "open",
        "fall",
        "rise",
        "pour",
        "gather",
        "arrive",
        "leave",
        "wind",
        "fire",
        "rain",
        "light",
        "shadow",
        "reveal",
    )
    return sum(1 for keyword in keywords if keyword in text)


def _visual_prompt(beat: str, style: str, *, clip_type: str) -> str:
    subject = _truncate(beat, 260)
    frame = (
        "source first frame for a cinematic video clip"
        if clip_type == "motion"
        else "cinematic still image"
    )
    return (
        f"{style}, {frame}. Visible subject and action: {subject}. "
        "Concrete environment with era-appropriate props and wardrobe, natural atmospheric lighting, "
        "clear focal hierarchy, expressive faces and hands where relevant, documentary realism, "
        "35mm lens feel, shallow depth of field, rich texture, no readable text, no captions, "
        "no title card, no watermark."
    )


def _motion_prompt(beat: str) -> str:
    subject = _truncate(beat, 180)
    return (
        "Slow controlled camera push with subtle parallax and natural subject micro-movement; "
        f"hold continuity on the same subject and setting: {subject}. "
        "No cuts, no new events, no text overlays, steady cinematic pacing."
    )


def _visual_intent(scene: dict, clip_type: str) -> str:
    purpose = str(scene.get("purpose") or scene.get("title") or "Support the scene voiceover.").strip()
    label = "Motion clip" if clip_type == "motion" else "Still clip"
    return f"{label} built to make the scene's emotional and narrative focus visible: {_truncate(purpose, 180)}"


def _anchor(beat: str) -> str | None:
    words = beat.split()
    return " ".join(words[:8]) if words else None


def _truncate(value: str, limit: int) -> str:
    subject = " ".join(value.replace("\n", " ").split())
    if len(subject) > limit:
        return subject[: limit - 3].rstrip() + "..."
    return subject
