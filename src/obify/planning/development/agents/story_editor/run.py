from __future__ import annotations

import re
from typing import Any

from obify.core.settings import PlanningSettings
from obify.planning.development.agents.base import RoleSpec
from obify.planning.development.agents.common import artifact
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult


SPEC = RoleSpec(
    role="story_editor",
    title="Story Editor",
    instructions=(
        "Enhance the source into the locked narrative source of truth. Use the producer brief, preserve "
        "source truth, separate factual claims from interpretation, and produce scene-ready narrative beats "
        "that later agents can follow without reinterpreting the raw story."
    ),
    expected_data={
        "enhanced_story": "string",
        "story_summary": "string",
        "core_promise": "string",
        "narrative_beats": [
            {
                "id": "string",
                "title": "string",
                "summary": "string",
                "source_anchor": "string",
                "emotional_state": "string",
                "must_preserve": ["string"],
                "visual_potential": "string",
            }
        ],
        "emotional_arc": [
            {
                "beat_id": "string",
                "emotion": "string",
                "intensity": "1-10 integer",
                "purpose": "string",
            }
        ],
        "story_contract": {
            "must_preserve": ["string"],
            "allowed_inference": ["string"],
            "must_not_invent": ["string"],
        },
        "truth_review": {
            "verified_source_claims": ["string"],
            "interpretive_framing": ["string"],
            "unsupported_or_risky_claims": ["string"],
        },
        "scene_writing_guidance": {
            "recommended_scene_count": "integer or string range",
            "target_duration": "string or null",
            "target_word_count": "integer or null",
            "voiceover_style": "string",
            "emphasize": ["string"],
            "avoid": ["string"],
        },
    },
)


def run(context: DevelopmentChainContext, settings: PlanningSettings) -> StageResult:
    del settings
    request = context.request
    producer = artifact(context, "producer")
    enhanced = request.body.strip()
    if producer.get("readiness") == "needs_story_edit":
        enhanced = (
            f"{enhanced}\n\n"
            "Agent story enhancement is required before final scene writing."
        )
    title = request.title or request.path.stem.replace("-", " ").replace("_", " ").title()
    truth_sensitivity = _string(producer.get("truth_sensitivity")) or "low"
    sentences = _sentences(enhanced)
    beats = _narrative_beats(sentences)
    contract = _story_contract(request.body, producer, truth_sensitivity)
    data = {
        "enhanced_story": enhanced,
        "story_summary": enhanced[:280],
        "core_promise": _core_promise(title, producer),
        "narrative_beats": beats,
        "emotional_arc": _emotional_arc(beats),
        "story_contract": contract,
        "truth_review": _truth_review(sentences, truth_sensitivity),
        "scene_writing_guidance": _scene_writing_guidance(beats, producer),
    }
    return StageResult(
        stage="story_editor",
        summary=f"Prepared locked narrative map with {len(beats)} beat(s).",
        data=data,
    )


def _sentences(text: str) -> list[str]:
    chunks = [
        item.strip()
        for item in re.split(r"(?<=[.!?])\s+|\n\s*\n", text)
        if item.strip()
    ]
    return chunks or [text.strip()]


def _narrative_beats(sentences: list[str]) -> list[dict[str, Any]]:
    beats: list[dict[str, Any]] = []
    grouped = _group_sentences(sentences)
    total = len(grouped)
    for index, group in enumerate(grouped, start=1):
        summary = " ".join(group).strip()
        beat_id = f"beat_{index:02d}"
        beats.append(
            {
                "id": beat_id,
                "title": _beat_title(summary, index),
                "summary": summary,
                "source_anchor": summary[:220],
                "emotional_state": "agent_interpretation_required",
                "must_preserve": [summary[:220]],
                "visual_potential": "agent_visual_interpretation_required",
            }
        )
    return beats


def _group_sentences(sentences: list[str]) -> list[list[str]]:
    groups: list[list[str]] = []
    buffer: list[str] = []
    words = 0
    for sentence in sentences:
        sentence_words = len(sentence.split())
        if buffer and words + sentence_words > 45:
            groups.append(buffer)
            buffer = []
            words = 0
        buffer.append(sentence)
        words += sentence_words
    if buffer:
        groups.append(buffer)
    return groups


def _beat_title(text: str, index: int) -> str:
    words = re.findall(r"[A-Za-z0-9']+", text)
    title_words = words[:5] or [f"Beat {index:02d}"]
    return " ".join(word.capitalize() for word in title_words)


def _story_contract(
    body: str,
    producer: dict[str, Any],
    truth_sensitivity: str,
) -> dict[str, list[str]]:
    producer_preserve = _string_list(producer.get("must_preserve"))
    must_preserve = producer_preserve or [body.strip()[:220]]
    allowed_inference = [
        "Visual atmosphere, pacing, and scene emphasis may be inferred from the source.",
    ]
    must_not_invent = [
        "Do not add unsupported factual claims or named characters.",
    ]
    if truth_sensitivity == "high":
        must_not_invent.append("Qualify or remove claims that cannot be traced to the source.")
    return {
        "must_preserve": must_preserve,
        "allowed_inference": allowed_inference,
        "must_not_invent": must_not_invent,
    }


def _truth_review(sentences: list[str], truth_sensitivity: str) -> dict[str, list[str]]:
    verified = sentences[:8]
    interpretive = []
    risky = []
    if truth_sensitivity == "high":
        risky.append("Any new historical, theological, or causal claim must be grounded or removed.")
    return {
        "verified_source_claims": verified,
        "interpretive_framing": interpretive,
        "unsupported_or_risky_claims": risky,
    }


def _scene_writing_guidance(
    beats: list[dict[str, Any]],
    producer: dict[str, Any],
) -> dict[str, Any]:
    avoid = _string_list(producer.get("must_preserve"))
    return {
        "recommended_scene_count": len(beats),
        "target_duration": _string(producer.get("target_duration")) or None,
        "target_word_count": producer.get("target_word_count") if isinstance(producer.get("target_word_count"), int) else None,
        "voiceover_style": _string(producer.get("tone")) or "clear, cinematic, restrained",
        "emphasize": _string_list(producer.get("editorial_priorities")),
        "avoid": avoid,
    }


def _emotional_arc(beats: list[dict[str, Any]]) -> list[dict[str, Any]]:
    arc = []
    for index, beat in enumerate(beats, start=1):
        arc.append(
            {
                "beat_id": beat["id"],
                "emotion": beat["emotional_state"],
                "intensity": None,
                "purpose": f"Agent should define the emotional purpose for {beat['title']}.",
            }
        )
    return arc


def _core_promise(title: str, producer: dict[str, Any]) -> str:
    goal = _string(producer.get("production_goal"))
    if goal:
        return goal
    return f"Agent should define the core promise for {title}."


def _string(value: Any) -> str:
    return value.strip() if isinstance(value, str) and value.strip() else ""


def _string_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [item.strip() for item in value if isinstance(item, str) and item.strip()]
    return []
