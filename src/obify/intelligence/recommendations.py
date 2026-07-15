from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

import yaml

from obify.discovery import DiscoveryIdea, DiscoveryResult
from obify.domain import NextVideoQueue, TopicOpportunity
from obify.intelligence.channel_memory import ChannelMemory
from obify.intelligence.opportunity_scoring import (
    TopicReference,
    configured_opportunity_weights,
    score_topic_opportunity,
    topic_similarity,
)
from obify.storage import ChannelRef


class RecommendationError(ValueError):
    """Raised when no reliable recommendation queue can be built."""


@dataclass(frozen=True)
class RecommendationOptions:
    shortlist_size: int = 10
    max_candidates: int = 50
    duplicate_threshold: float = 0.82
    weights: dict[str, float] | None = None


def build_next_video_recommendations(
    channel: ChannelRef,
    memory: ChannelMemory,
    *,
    discovery: DiscoveryResult | None = None,
    existing_queue: NextVideoQueue | None = None,
    options: RecommendationOptions | None = None,
) -> NextVideoQueue:
    """Create a ranked queue from saved discovery and durable channel memory."""

    options = options or RecommendationOptions()
    if options.shortlist_size < 1:
        raise RecommendationError("shortlist_size must be at least 1.")
    if options.max_candidates < options.shortlist_size:
        raise RecommendationError("max_candidates must be at least shortlist_size.")
    if not 0.5 <= options.duplicate_threshold <= 1:
        raise RecommendationError("duplicate_threshold must be between 0.5 and 1.")
    weights = configured_opportunity_weights(options.weights)
    candidates = _candidate_opportunities(
        memory, discovery=discovery, existing_queue=existing_queue
    )
    if not candidates:
        raise RecommendationError(
            "No recommendation inputs are available. Add topic-map entries, manual opportunities, "
            "or run `obify discover ideas <channel>` first."
        )
    references = (
        *load_episode_topic_references(channel),
        *_queue_references(existing_queue),
    )
    scored = tuple(
        score_topic_opportunity(
            candidate,
            memory=memory,
            references=references,
            weights=weights,
            duplicate_threshold=options.duplicate_threshold,
        )[0]
        for candidate in candidates
    )
    selected_id = (
        existing_queue.selected_opportunity_id
        if existing_queue is not None and existing_queue.selected_opportunity_id
        else memory.selected_opportunity_id
    )
    ranked = sorted(
        scored,
        key=lambda item: (
            item.status == "rejected",
            -(item.overall_score or 0),
            item.opportunity_id,
        ),
    )
    eligible_ids = [
        item.opportunity_id
        for item in ranked
        if item.status != "rejected" and item.opportunity_id != selected_id
    ][: options.shortlist_size]
    finalized = tuple(
        replace(
            item,
            status="selected"
            if item.opportunity_id == selected_id
            else "shortlisted"
            if item.opportunity_id in eligible_ids
            else item.status
            if item.status == "rejected"
            else "candidate",
            metadata={**item.metadata, "rank": index},
        )
        for index, item in enumerate(ranked[: options.max_candidates], start=1)
    )
    selected_id = (
        selected_id
        if selected_id and any(item.opportunity_id == selected_id for item in finalized)
        else None
    )
    if selected_id is None:
        finalized = tuple(
            replace(item, status="shortlisted") if item.status == "selected" else item
            for item in finalized
        )
    duplicate_count = sum(item.status == "rejected" for item in finalized)
    return NextVideoQueue(
        channel_id=channel.channel_id,
        opportunities=finalized,
        selected_opportunity_id=selected_id,
        source_memory_version=memory.memory_version,
        generated_at=datetime.now(timezone.utc).isoformat(),
        weights=weights,
        metadata={
            "selection_policy": "explicit",
            "candidate_count": len(finalized),
            "shortlisted_count": sum(item.status == "shortlisted" for item in finalized),
            "duplicate_count": duplicate_count,
            "discovery_idea_count": len(discovery.ideas) if discovery is not None else 0,
            "topic_map_count": len(memory.topics),
            "duplicate_threshold": options.duplicate_threshold,
            "experiment_follow_up_clusters": _learning_follow_up_clusters(channel),
        },
    )


def load_episode_topic_references(channel: ChannelRef) -> tuple[TopicReference, ...]:
    """Build duplicate-check references from existing channel episodes."""

    videos_dir = channel.root / "videos"
    if not videos_dir.exists():
        return ()
    references: list[TopicReference] = []
    for episode in sorted(path for path in videos_dir.iterdir() if path.is_dir()):
        if episode.name.startswith("__"):
            continue
        text = _episode_topic_text(episode)
        if text:
            references.append(
                TopicReference(
                    reference_id=f"episode:{episode.name}",
                    text=text,
                    source="episode",
                )
            )
    return tuple(references)


def _candidate_opportunities(
    memory: ChannelMemory,
    *,
    discovery: DiscoveryResult | None,
    existing_queue: NextVideoQueue | None,
) -> tuple[TopicOpportunity, ...]:
    candidates: list[TopicOpportunity] = []
    for item in memory.opportunities:
        if item.status not in {"produced", "rejected"}:
            candidates.append(
                replace(
                    item,
                    metadata={"candidate_source": "manual", **item.metadata},
                )
            )
    if discovery is not None:
        candidates.extend(_from_discovery(item, memory) for item in discovery.ideas)
    candidates.extend(
        _from_topic_map(item, memory)
        for item in memory.topics
        if item.status in {"active", "experimental"}
    )
    if existing_queue is not None and existing_queue.selected_opportunity_id:
        selected = next(
            (
                item
                for item in existing_queue.opportunities
                if item.opportunity_id == existing_queue.selected_opportunity_id
            ),
            None,
        )
        if selected is not None:
            candidates.append(selected)
    return _merge_exact_candidates(tuple(candidates))


def _from_discovery(idea: DiscoveryIdea, memory: ChannelMemory) -> TopicOpportunity:
    opportunity_id = _stable_opportunity_id("discovery", idea.idea_id, idea.title)
    audience_question = _closest_audience_question(idea.title + " " + idea.summary, memory)
    provider_score = idea.metadata.get("score")
    return TopicOpportunity(
        opportunity_id=opportunity_id,
        topic=idea.title,
        angle=idea.angle or idea.summary,
        audience_question=audience_question,
        target_viewer=memory.strategy.target_audience,
        viewer_tension=audience_question,
        viewer_promise=_bounded_text(idea.summary),
        title_directions=(idea.title,),
        evidence_ids=(f"discovery:{idea.idea_id}",),
        metadata={
            "candidate_source": "discovery",
            "discovery_idea_id": idea.idea_id,
            "source_urls": idea.source_urls,
            "provider_rank": idea.metadata.get("provider_rank"),
            "provider_score": provider_score,
        },
    )


def _from_topic_map(item, memory: ChannelMemory) -> TopicOpportunity:
    audience_question = _closest_audience_question(
        " ".join((item.topic, item.audience_need)),
        memory,
    )
    angle = item.angles[0] if item.angles else item.audience_need
    viewer_promise = (
        f"Understand {item.topic} and what it means for {memory.strategy.target_audience}."
        if memory.strategy.target_audience
        else f"Understand {item.topic} and its practical consequences."
    )
    return TopicOpportunity(
        opportunity_id=_stable_opportunity_id("topic", item.topic_id, item.topic),
        topic=item.topic,
        angle=angle,
        audience_question=audience_question,
        target_viewer=memory.strategy.target_audience,
        viewer_tension=item.audience_need or audience_question,
        viewer_promise=viewer_promise,
        title_directions=(item.topic,),
        metadata={
            "candidate_source": "topic_map",
            "topic_id": item.topic_id,
            "topic_priority": item.priority,
            "production_effort": 0.25,
        },
    )


def _merge_exact_candidates(
    candidates: tuple[TopicOpportunity, ...],
) -> tuple[TopicOpportunity, ...]:
    merged: dict[str, TopicOpportunity] = {}
    source_priority = {"manual": 3, "discovery": 2, "topic_map": 1}
    for candidate in candidates:
        key = _normalized_topic(candidate.topic)
        if not key:
            key = candidate.opportunity_id
        existing = merged.get(key)
        if existing is None:
            merged[key] = candidate
            continue
        existing_source = str(existing.metadata.get("candidate_source") or "manual")
        candidate_source = str(candidate.metadata.get("candidate_source") or "manual")
        primary, secondary = (
            (candidate, existing)
            if source_priority.get(candidate_source, 0) > source_priority.get(existing_source, 0)
            else (existing, candidate)
        )
        origins = tuple(
            dict.fromkeys(
                (
                    *tuple(primary.metadata.get("origins") or ()),
                    str(primary.metadata.get("candidate_source") or "manual"),
                    str(secondary.metadata.get("candidate_source") or "manual"),
                )
            )
        )
        merged[key] = replace(
            primary,
            evidence_ids=tuple(dict.fromkeys((*primary.evidence_ids, *secondary.evidence_ids))),
            metadata={**secondary.metadata, **primary.metadata, "origins": origins},
        )
    return tuple(sorted(merged.values(), key=lambda item: item.opportunity_id))


def _queue_references(queue: NextVideoQueue | None) -> tuple[TopicReference, ...]:
    if queue is None:
        return ()
    return tuple(
        TopicReference(
            reference_id=item.opportunity_id,
            text=" ".join((item.topic, item.angle, item.viewer_promise)),
            source="queue",
        )
        for item in queue.opportunities
        if item.status != "rejected"
    )


def _episode_topic_text(episode: Path) -> str:
    parts: list[str] = []
    config_path = episode / "obify.yaml"
    if config_path.exists():
        try:
            raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
        except (OSError, UnicodeError, yaml.YAMLError):
            raw = {}
        if isinstance(raw, dict):
            for key in ("title", "prompt", "source_prompt"):
                value = raw.get(key)
                if isinstance(value, str) and value.strip():
                    parts.append(value.strip())
    input_path = episode / "input.md"
    if input_path.exists():
        try:
            for line in input_path.read_text(encoding="utf-8").splitlines():
                if line.lstrip().startswith("#"):
                    parts.append(line.lstrip("# ").strip())
                    break
        except (OSError, UnicodeError):
            pass
    if not parts:
        parts.append(episode.name.replace("-", " "))
    return " ".join(dict.fromkeys(parts))


def _closest_audience_question(text: str, memory: ChannelMemory) -> str:
    accepted = tuple(item for item in memory.audience_questions if item.status == "accepted")
    if not accepted:
        return ""
    item, similarity = max(
        ((item, topic_similarity(text, item.question)) for item in accepted),
        key=lambda pair: (pair[1], pair[0].question_id),
    )
    return item.question if similarity >= 0.2 else ""


def _stable_opportunity_id(prefix: str, source_id: str, topic: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:36] or "topic"
    digest = hashlib.sha256(f"{source_id}|{topic}".encode("utf-8")).hexdigest()[:8]
    return f"{prefix}-{slug}-{digest}"


def _normalized_topic(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.lower()))




def _learning_follow_up_clusters(channel: ChannelRef) -> tuple[dict[str, object], ...]:
    path = channel.learning_report_path
    if not path.exists():
        return ()
    try:
        report = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return ()
    patterns = report.get("patterns") if isinstance(report, dict) else None
    if not isinstance(patterns, list):
        return ()
    clusters = []
    for item in patterns:
        if not isinstance(item, dict):
            continue
        clusters.append(
            {
                "pattern_key": str(item.get("pattern_key") or ""),
                "state": str(item.get("state") or ""),
                "confidence": item.get("confidence"),
                "video_ids": tuple(str(value) for value in item.get("video_ids") or ()),
                "recommended_next_action": str(item.get("recommended_next_action") or ""),
            }
        )
    return tuple(clusters[:5])

def _bounded_text(value: str, limit: int = 500) -> str:
    text = " ".join(value.split())
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."
