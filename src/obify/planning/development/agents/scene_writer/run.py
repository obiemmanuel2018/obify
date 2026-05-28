from __future__ import annotations

from typing import Any

from obify.core.settings import PlanningSettings
from obify.planning.development.agents.base import RoleSpec
from obify.planning.development.agents.common import artifact, scene_title, story_chunks
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult


SPEC = RoleSpec(
    role="scene_writer",
    title="Scene Writer",
    instructions=(
        "Turn the Story Editor's locked narrative beats into production scenes. Use narrative_beats, "
        "scene_writing_guidance, source_anchor, story_contract, and truth_review as the source of truth; preserve "
        "beat ids through source_beat_id. "
        "Write spoken narration, not article prose: clear rhythm, natural breath points, one dramatic job per scene, "
        "and one listener-facing turn. Do not add dialogue, named characters, dates, locations, events, miracles, "
        "causal claims, or moral conclusions unless locked by the Story Editor. "
        "Open with immediate stakes when the format calls for it, build pressure cleanly through middle scenes, and "
        "resolve the promise without unsupported conclusions. "
        "Give Visual Director and Sound & Music Designer concrete handles already supported by the beat: visible "
        "actions, objects, emotional shifts, pauses, silence, and sensory details. "
        "Every narrated scene needs duration_target estimated from voiceover runtime; include word_count_target when "
        "useful and keep timing near 2.2-2.6 spoken words per second. Scene fields must be self-contained; if a motif "
        "recurs, restate the exact image, sound, or feeling."
    ),
    expected_data={
        "scenes": [
            {
                "id": "string",
                "title": "string",
                "duration_target": "required estimated runtime string for this scene, such as '35s' or '1:10'",
                "characters": ["string"],
                "source_beat_id": "string or null",
                "source_anchor": "string or null",
                "story_beat": "string",
                "purpose": "string",
                "voiceover": "string or null",
                "voiceover_direction": "string or null",
                "word_count_target": "integer or null",
            }
        ]
    },
)


def run(context: DevelopmentChainContext, settings: PlanningSettings) -> StageResult:
    del settings
    story_editor = artifact(context, "story_editor")
    guidance = story_editor.get("scene_writing_guidance") if isinstance(story_editor.get("scene_writing_guidance"), dict) else {}
    beats = _beats(story_editor)
    if beats:
        items = [_scene_from_beat(index, beat, guidance, len(beats)) for index, beat in enumerate(beats, start=1)]
        return StageResult(stage="scene_writer", summary=f"Wrote {len(items)} scene(s) from locked narrative beats.", data={"scenes": items})
    story = story_editor.get("enhanced_story") or context.request.body
    chunks = story_chunks(str(story))
    items = []
    for index, chunk in enumerate(chunks, start=1):
        items.append(
            {
                "id": f"scene_{index:02d}",
                "title": scene_title(chunk, index),
                "duration_target": _duration_hint(chunk),
                "characters": [],
                "source_beat_id": None,
                "source_anchor": chunk[:220],
                "story_beat": chunk,
                "purpose": _fallback_purpose(index, len(chunks), chunk),
                "voiceover": chunk,
                "voiceover_direction": _voiceover_direction(index, len(chunks)),
                "word_count_target": None,
            }
        )
    return StageResult(stage="scene_writer", summary=f"Wrote {len(items)} scene(s).", data={"scenes": items})


def _beats(story_editor: dict[str, Any]) -> list[dict[str, Any]]:
    value = story_editor.get("narrative_beats")
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict) and str(item.get("summary") or "").strip()]


def _scene_from_beat(index: int, beat: dict[str, Any], guidance: dict[str, Any], beat_count: int) -> dict[str, Any]:
    summary = str(beat.get("summary") or "").strip()
    title = str(beat.get("title") or "").strip() or scene_title(summary, index)
    voiceover_style = str(guidance.get("voiceover_style") or "").strip()
    target_words = _scene_word_target(guidance, beat_count)
    return {
        "id": f"scene_{index:02d}",
        "title": title,
        "duration_target": _duration_hint_from_words(target_words, summary),
        "characters": _beat_characters(beat),
        "source_beat_id": beat.get("id"),
        "source_anchor": beat.get("source_anchor"),
        "story_beat": summary,
        "purpose": _purpose(beat),
        "voiceover": _voiceover(summary, beat=beat, target_words=target_words, scene_index=index, scene_count=beat_count),
        "voiceover_direction": _beat_voiceover_direction(index, beat_count, str(beat.get("emotional_state") or ""), voiceover_style),
        "word_count_target": target_words,
    }


def _beat_characters(beat: dict[str, Any]) -> list[str]:
    value = beat.get("characters")
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _purpose(beat: dict[str, Any]) -> str:
    emotion = str(beat.get("emotional_state") or "").strip()
    title = str(beat.get("title") or "this beat").strip()
    visual = str(beat.get("visual_potential") or "").strip()
    audio = str(beat.get("audio_potential") or "").strip()
    if emotion:
        base = f"Turn {title} into a clear narrated scene that advances the locked beat through {emotion}."
    else:
        base = f"Turn {title} into a clear narrated scene that advances the locked beat."
    handles = "; ".join(item for item in (visual, audio) if item)
    if handles:
        return f"{base} Give downstream agents concrete handles from the beat: {handles}"
    return base


def _voiceover(
    text: str,
    *,
    beat: dict[str, Any] | None = None,
    target_words: int | None = None,
    scene_index: int = 1,
    scene_count: int = 1,
) -> str:
    base = " ".join(text.split())
    if not beat or not target_words or len(base.split()) >= min(target_words, 70):
        return base
    emotion = str(beat.get("emotional_state") or "").strip()
    source_anchor = str(beat.get("source_anchor") or "").strip()
    if scene_index == 1:
        reflection = "The question is immediate, and the scene should let the weight of it arrive without explaining it away."
    elif scene_index == scene_count:
        reflection = "The scene should resolve with restraint, leaving the meaning clear and the final image alive."
    else:
        reflection = "The pressure should build carefully, with each detail pointing back to the source rather than away from it."
    parts = [base]
    if emotion:
        parts.append(f"Hold the narration in {emotion}, letting the emotion shape the pace without adding new facts.")
    if source_anchor and source_anchor not in base:
        parts.append(f"Keep the source anchor in view: {source_anchor}")
    parts.append(reflection)
    return " ".join(parts)


def _beat_voiceover_direction(index: int, scene_count: int, emotion: str, style: str) -> str:
    base = style or _voiceover_direction(index, scene_count)
    if style:
        if scene_count == 1:
            base = f"{base}; clear spoken rhythm; leave space after the central image"
        elif index == 1:
            base = f"{base}; open with immediate stakes"
        elif index == scene_count:
            base = f"{base}; let the closing image linger"
        else:
            base = f"{base}; build pressure without rushing"
    if emotion:
        return f"{base}; emotional state: {emotion}; speak with clear breath points and restrained cinematic pacing"
    return base


def _duration_hint(text: str) -> str:
    words = len(text.split())
    seconds = max(6, min(15, round(words / 2.4)))
    return f"{seconds}s"


def _duration_hint_from_words(target_words: int | None, fallback_text: str) -> str:
    words = target_words or len(fallback_text.split())
    seconds = max(6, round(words / 2.4))
    minutes, remainder = divmod(seconds, 60)
    if minutes:
        return f"{minutes}:{remainder:02d}"
    return f"{seconds}s"


def _scene_word_target(guidance: dict[str, Any], beat_count: int) -> int | None:
    value = guidance.get("target_word_count") or guidance.get("total_word_count")
    if not isinstance(value, int) or value <= 0 or beat_count <= 0:
        return None
    return max(35, round(value / beat_count))


def _voiceover_direction(index: int, scene_count: int) -> str:
    if scene_count == 1:
        return "tone: intimate, reflective; clear spoken rhythm; leave space after the central image"
    if index == 1:
        return "tone: serious, intimate; open with immediate stakes\npause after first sentence: 0.6s"
    if index == scene_count:
        return "tone: reflective, resolved; let the closing image linger\npause after first sentence: 0.8s"
    return "tone: thoughtful, restrained; build pressure without rushing"


def _fallback_purpose(index: int, scene_count: int, text: str) -> str:
    if scene_count == 1:
        return "Shape the source into one complete narrated scene with a clear emotional turn and filmable image."
    if index == 1:
        return "Open with immediate stakes and give the viewer a reason to keep watching."
    if index == scene_count:
        return "Resolve the narrative promise with restraint and a memorable final image or thought."
    return "Escalate the story pressure while keeping narration grounded in the source beat."
