from __future__ import annotations

import json
from typing import Any

from obify.domain.channel_strategy import TopicOpportunity
from obify.intelligence.channel.channel_memory import ChannelMemory


DEFAULT_PROJECTION_MAX_CHARS = 12_000
DEFAULT_PROJECTION_MAX_ITEMS = 8
MIN_PROJECTION_MAX_CHARS = 256


def build_channel_memory_projection(
    memory: ChannelMemory,
    *,
    selected_opportunity: TopicOpportunity | None = None,
    max_chars: int = DEFAULT_PROJECTION_MAX_CHARS,
    max_items_per_section: int = DEFAULT_PROJECTION_MAX_ITEMS,
) -> dict[str, Any]:
    """Build a deterministic, prompt-safe projection of accepted channel memory."""

    if max_chars < MIN_PROJECTION_MAX_CHARS:
        raise ValueError(f"max_chars must be at least {MIN_PROJECTION_MAX_CHARS}.")
    if max_items_per_section < 1:
        raise ValueError("max_items_per_section must be at least 1.")

    strategy = memory.strategy
    projection: dict[str, Any] = {
        "schema_version": 1,
        "channel": {
            "channel_id": _bounded_text(strategy.channel_id, 120),
            "promise": _bounded_text(strategy.channel_promise),
            "target_audience": _bounded_text(strategy.target_audience),
            "content_pillars": _bounded_strings(
                strategy.content_pillars,
                max_items_per_section,
            ),
            "exclusions": _bounded_strings(strategy.exclusions, max_items_per_section),
            "voice_principles": _bounded_strings(
                strategy.voice_principles,
                max_items_per_section,
            ),
            "evidence_principles": _bounded_strings(
                strategy.evidence_principles,
                max_items_per_section,
            ),
            "visual_principles": _bounded_strings(
                strategy.visual_principles,
                max_items_per_section,
            ),
            "packaging_principles": _bounded_strings(
                strategy.packaging_principles,
                max_items_per_section,
            ),
            "retention_principles": _bounded_strings(
                strategy.retention_principles,
                max_items_per_section,
            ),
        },
        "selected_opportunity": _opportunity_projection(selected_opportunity),
        "topics": [
            {
                "topic_id": item.topic_id,
                "topic": _bounded_text(item.topic),
                "pillar": _bounded_text(item.pillar, 200),
                "audience_need": _bounded_text(item.audience_need),
                "angles": _bounded_strings(item.angles, 4),
                "status": item.status,
            }
            for item in sorted(
                (item for item in memory.topics if item.status in {"active", "experimental"}),
                key=lambda item: (-(item.priority or 0), item.topic_id),
            )[:max_items_per_section]
        ],
        "packaging_patterns": [
            {
                "pattern_id": item.pattern_id,
                "statement": _bounded_text(item.statement),
                "use_when": _bounded_text(item.use_when),
                "avoid_when": _bounded_text(item.avoid_when),
                "confidence": item.confidence,
            }
            for item in _accepted_by_confidence(memory.packaging_patterns)[:max_items_per_section]
        ],
        "retention_lessons": [
            {
                "lesson_id": item.lesson_id,
                "statement": _bounded_text(item.statement),
                "recommended_action": _bounded_text(item.recommended_action),
                "applies_to": _bounded_strings(item.applies_to, 4),
                "confidence": item.confidence,
            }
            for item in _accepted_by_confidence(memory.retention_lessons)[:max_items_per_section]
        ],
        "audience_questions": [
            {
                "question_id": item.question_id,
                "question": _bounded_text(item.question),
                "theme": _bounded_text(item.theme, 200),
                "intent": _bounded_text(item.intent, 200),
            }
            for item in sorted(
                (item for item in memory.audience_questions if item.status == "accepted"),
                key=lambda item: (-(item.priority or 0), item.question_id),
            )[:max_items_per_section]
        ],
        "learned_lessons": [
            {
                "lesson_id": item.lesson_id,
                "category": item.category,
                "statement": _bounded_text(item.statement),
                "recommended_action": _bounded_text(item.recommended_action),
                "applies_to": _bounded_strings(item.applies_to, 4),
                "confidence": item.confidence,
                "sample_size": item.sample_size,
            }
            for item in sorted(
                (item for item in memory.strategy_lessons if item.status == "accepted"),
                key=lambda item: (-item.confidence, item.lesson_id),
            )[:max_items_per_section]
        ],
        "provenance": {
            "memory_version": memory.memory_version,
            "sources": [
                {
                    "path": source.source_path,
                    "document_version": source.document_version,
                    "sha256": source.source_sha256,
                }
                for source in memory.source_provenance
            ],
        },
        "truncated": False,
    }
    return _fit_projection(projection, max_chars=max_chars)


def projection_char_count(projection: dict[str, Any]) -> int:
    return len(json.dumps(projection, ensure_ascii=True, sort_keys=True, separators=(",", ":")))


def _fit_projection(projection: dict[str, Any], *, max_chars: int) -> dict[str, Any]:
    shrink_order = (
        "learned_lessons",
        "audience_questions",
        "retention_lessons",
        "packaging_patterns",
        "topics",
    )
    while projection_char_count(projection) > max_chars:
        changed = False
        for key in shrink_order:
            values = projection.get(key)
            if isinstance(values, list) and values:
                values.pop()
                projection["truncated"] = True
                changed = True
                break
        if changed:
            continue
        provenance = projection.get("provenance")
        sources = provenance.get("sources") if isinstance(provenance, dict) else None
        if isinstance(sources, list) and sources:
            sources.pop()
            projection["truncated"] = True
            continue
        channel = projection.get("channel")
        if isinstance(channel, dict):
            for key in (
                "retention_principles",
                "packaging_principles",
                "visual_principles",
                "evidence_principles",
                "voice_principles",
                "exclusions",
                "content_pillars",
            ):
                values = channel.get(key)
                if isinstance(values, list) and values:
                    values.pop()
                    projection["truncated"] = True
                    changed = True
                    break
        if changed:
            continue
        return _minimal_projection(projection, max_chars=max_chars)
    return projection


def _minimal_projection(projection: dict[str, Any], *, max_chars: int) -> dict[str, Any]:
    channel = projection.get("channel") if isinstance(projection.get("channel"), dict) else {}
    provenance = (
        projection.get("provenance") if isinstance(projection.get("provenance"), dict) else {}
    )
    minimal = {
        "schema_version": 1,
        "channel_id": _bounded_text(channel.get("channel_id"), 80),
        "channel_promise": _bounded_text(channel.get("promise"), 120),
        "memory_version": provenance.get("memory_version"),
        "truncated": True,
    }
    while projection_char_count(minimal) > max_chars and minimal["channel_promise"]:
        minimal["channel_promise"] = minimal["channel_promise"][:-20]
    return minimal


def _opportunity_projection(opportunity: TopicOpportunity | None) -> dict[str, Any] | None:
    if opportunity is None:
        return None
    return {
        "opportunity_id": opportunity.opportunity_id,
        "topic": _bounded_text(opportunity.topic),
        "angle": _bounded_text(opportunity.angle),
        "target_viewer": _bounded_text(opportunity.target_viewer),
        "viewer_tension": _bounded_text(opportunity.viewer_tension),
        "viewer_promise": _bounded_text(opportunity.viewer_promise),
        "click_trigger": _bounded_text(opportunity.click_trigger),
        "payoff": _bounded_text(opportunity.payoff),
        "title_directions": _bounded_strings(opportunity.title_directions, 4),
        "thumbnail_concept": _bounded_text(opportunity.thumbnail_concept),
        "opening_contract": _bounded_text(opportunity.opening_contract),
    }


def _accepted_by_confidence(items):
    return sorted(
        (item for item in items if item.status == "accepted"),
        key=lambda item: (
            -(item.confidence or 0),
            getattr(item, "pattern_id", "") or getattr(item, "lesson_id", ""),
        ),
    )


def _bounded_strings(values, limit: int) -> list[str]:
    return [_bounded_text(value) for value in tuple(values)[:limit] if _bounded_text(value)]


def _bounded_text(value: Any, limit: int = 500) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 3)].rstrip() + "..."
