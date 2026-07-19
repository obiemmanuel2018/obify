from __future__ import annotations

from dataclasses import asdict
from typing import Any

from obify.intelligence.channel.channel_memory import ChannelMemory
from obify.intelligence.strategy.projection import (
    DEFAULT_PROJECTION_MAX_CHARS,
    build_channel_memory_projection,
    projection_char_count,
)
from obify.intelligence.strategy.strategy_builder import select_topic_opportunity


def channel_memory_summary(
    memory: ChannelMemory,
    *,
    max_chars: int = DEFAULT_PROJECTION_MAX_CHARS,
) -> dict[str, Any]:
    """Return a creator-facing summary and the exact prompt projection."""

    selected = select_topic_opportunity(memory)
    projection = build_channel_memory_projection(
        memory,
        selected_opportunity=selected,
        max_chars=max_chars,
    )
    queue = memory.recommendation_queue
    return {
        "valid": True,
        "channel_id": memory.strategy.channel_id,
        "channel_promise": memory.strategy.channel_promise,
        "target_audience": memory.strategy.target_audience,
        "content_pillars": memory.strategy.content_pillars,
        "selected_opportunity_id": memory.selected_opportunity_id,
        "counts": {
            "opportunities": len(memory.opportunities),
            "topics": len(memory.topics),
            "packaging_patterns": len(memory.packaging_patterns),
            "accepted_packaging_patterns": sum(
                item.status == "accepted" for item in memory.packaging_patterns
            ),
            "retention_lessons": len(memory.retention_lessons),
            "accepted_retention_lessons": sum(
                item.status == "accepted" for item in memory.retention_lessons
            ),
            "audience_questions": len(memory.audience_questions),
            "strategy_lessons": len(memory.strategy_lessons),
            "accepted_strategy_lessons": sum(
                item.status == "accepted" for item in memory.strategy_lessons
            ),
            "candidate_strategy_lessons": sum(
                item.status == "candidate" for item in memory.strategy_lessons
            ),
            "accepted_audience_questions": sum(
                item.status == "accepted" for item in memory.audience_questions
            ),
        },
        "memory_version": memory.memory_version,
        "recommendation_queue": None
        if queue is None
        else {
            "document_version": queue.document_version,
            "candidate_count": len(queue.opportunities),
            "shortlisted_count": sum(item.status == "shortlisted" for item in queue.opportunities),
            "selected_opportunity_id": queue.selected_opportunity_id,
            "generated_at": queue.generated_at,
            "source_memory_version": queue.source_memory_version,
        },
        "sources": tuple(asdict(source) for source in memory.source_provenance),
        "projection_chars": projection_char_count(projection),
        "projection_max_chars": max_chars,
        "projection": projection,
    }
