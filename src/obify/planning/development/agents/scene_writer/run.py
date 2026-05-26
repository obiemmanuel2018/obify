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
        "Turn the Story Editor's locked narrative beats into production scenes. Use narrative_beats as the "
        "source of truth when present, follow scene_writing_guidance, preserve beat ids and source anchors, "
        "and write voiceover depth that matches the Producer's target_duration and target_word_count. "
        "For YouTube-ready longform, protect the first 15 seconds with immediate stakes, then expand "
        "context and interpretation without padding. Every narrated scene must include duration_target, estimated "
        "from the intended voiceover runtime for that scene; do not leave duration_target null unless the scene is "
        "intentionally untimed/silent and explain that in the scene purpose. Scene directions must be self-contained; "
        "avoid relational motif-recall wording that depends on previous scenes. If a motif recurs, restate the exact "
        "image, sound, or feeling instead."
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
                "id": f"scene-{index:02d}",
                "title": scene_title(chunk, index),
                "duration_target": _duration_hint(chunk),
                "characters": [],
                "source_beat_id": None,
                "source_anchor": chunk[:220],
                "story_beat": chunk,
                "purpose": "Advance the story with a clear visual beat.",
                "voiceover": chunk,
                "voiceover_direction": _voiceover_direction(index, len(chunks)),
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
        "id": f"scene-{index:02d}",
        "title": title,
        "duration_target": _duration_hint_from_words(target_words, summary),
        "characters": _beat_characters(beat),
        "source_beat_id": beat.get("id"),
        "source_anchor": beat.get("source_anchor"),
        "story_beat": summary,
        "purpose": _purpose(beat),
        "voiceover": _voiceover(summary),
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
    if emotion:
        return f"Advance the locked narrative beat through {emotion}."
    return "Advance the locked narrative beat."


def _voiceover(text: str) -> str:
    return " ".join(text.split())


def _beat_voiceover_direction(index: int, scene_count: int, emotion: str, style: str) -> str:
    base = style or _voiceover_direction(index, scene_count)
    if emotion:
        return f"{base}; emotional state: {emotion}"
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
        return "tone: intimate, reflective"
    if index == 1:
        return "tone: serious, intimate\npause after first sentence: 0.6s"
    if index == scene_count:
        return "tone: reflective, resolved\npause after first sentence: 0.8s"
    return "tone: thoughtful, restrained"
