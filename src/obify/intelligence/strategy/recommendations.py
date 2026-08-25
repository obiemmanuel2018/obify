from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

import yaml

from obify.intelligence.strategy.discovery import DiscoveryIdea, DiscoveryResult
from obify.domain import NextVideoQueue, TopicOpportunity
from obify.intelligence.channel.channel_memory import ChannelMemory
from obify.intelligence.strategy.opportunity_scoring import (
    TopicReference,
    configured_opportunity_weights,
    score_topic_opportunity,
    topic_similarity,
)
from obify.storage import ChannelRef


class RecommendationError(ValueError):
    """Raised when no reliable recommendation queue can be built."""


@dataclass(frozen=True)
class _MarketEvidenceQuality:
    rejection_reason: str | None
    channel_specificity_matches: tuple[str, ...] = ()
    topic_label_quality: str = "accepted"


_QUALITY_GATE_REASONS = (
    "channel_exclusion",
    "insufficient_source_breadth",
    "thin_deterministic_evidence",
    "weak_deterministic_label",
    "explicitly_outside_channel_scope",
    "insufficient_channel_specificity",
)

_SPECIALIZED_CONTEXT_TERMS = (
    "cross border",
    "crossborder",
    "borders",
    "international",
    "global",
    "globally mobile",
    "abroad",
    "overseas",
    "foreign",
    "currency",
    "exchange rate",
    "remittance",
    "immigrant",
    "immigrants",
    "immigration",
    "expat",
    "expats",
    "diaspora",
    "migrant",
    "migrants",
    "newcomer",
    "newcomers",
    "nri",
    "relocation",
)

_STRATEGY_ANCHOR_STOP_WORDS = {
    "about",
    "adult",
    "adults",
    "audience",
    "channel",
    "clearly",
    "content",
    "creator",
    "creators",
    "everyday",
    "explain",
    "financial",
    "help",
    "people",
    "practical",
    "show",
    "understand",
    "viewer",
    "viewers",
    "working",
}

_LABEL_NOISE_WORDS = {
    "a",
    "an",
    "and",
    "best",
    "for",
    "guide",
    "how",
    "in",
    "news",
    "of",
    "the",
    "to",
    "update",
    "video",
    "what",
    "why",
}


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
    additional_references: tuple[TopicReference, ...] = (),
    excluded_opportunity_ids: tuple[str, ...] = (),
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
    excluded_ids = set(excluded_opportunity_ids)
    candidates = tuple(
        candidate for candidate in candidates if candidate.opportunity_id not in excluded_ids
    )
    if not candidates:
        raise RecommendationError(
            "No recommendation inputs are available. Add topic-map entries, manual opportunities, "
            "or run `obify discover web-ideas <channel>` first."
        )
    references = (
        *load_episode_topic_references(channel),
        *additional_references,
        *_queue_references(existing_queue),
    )
    scored = tuple(
        score_topic_opportunity(
            candidate,
            memory=memory,
            references=tuple(
                reference
                for reference in references
                if reference.reference_id != candidate.opportunity_id
            ),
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
    if selected_id in excluded_ids:
        selected_id = None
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
    quality_gate_rejection_counts = {
        reason: sum(item.metadata.get("rejection_reason") == reason for item in finalized)
        for reason in _QUALITY_GATE_REASONS
        if any(item.metadata.get("rejection_reason") == reason for item in finalized)
    }
    coverage_counts = {
        classification: sum(
            item.metadata.get("scorecard", {}).get("coverage_classification") == classification
            for item in finalized
        )
        for classification in ("new", "adjacent", "repeat")
    }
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
            "additional_reference_count": len(additional_references),
            "excluded_opportunity_count": len(excluded_ids),
            "quality_gate_rejection_counts": quality_gate_rejection_counts,
            "coverage_classification_counts": coverage_counts,
            "experiment_follow_up_clusters": _learning_follow_up_clusters(channel),
        },
    )


def load_episode_topic_references(channel: ChannelRef) -> tuple[TopicReference, ...]:
    """Build duplicate-check references from existing channel episodes."""

    videos_dir = channel.root / "videos"
    if not videos_dir.exists():
        return ()
    references: list[TopicReference] = []
    # An episode becomes channel knowledge as soon as its creator-facing input exists. Waiting for
    # obify.yaml leaves newly created episodes out of duplicate checks and stale recommendations.
    episode_roots = sorted(
        {path.parent for path in videos_dir.rglob("obify.yaml")}
        | {path.parent for path in videos_dir.rglob("input.md")}
    )
    for episode in episode_roots:
        relative_parts = episode.relative_to(videos_dir).parts
        if any(part.startswith("__") for part in relative_parts):
            continue
        text = _episode_topic_text(episode)
        if text:
            coverage_text = _episode_coverage_text(episode, fallback=text)
            references.append(
                TopicReference(
                    reference_id=f"episode:{episode.name}",
                    text=text,
                    source="episode",
                    coverage_text=coverage_text,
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
    prior_queue_ids = {
        item.opportunity_id
        for item in (existing_queue.opportunities if existing_queue is not None else ())
    }
    for item in memory.opportunities:
        if item.opportunity_id in prior_queue_ids:
            continue
        if item.status not in {"produced", "rejected"}:
            candidates.append(
                replace(
                    item,
                    metadata={"candidate_source": "manual", **item.metadata},
                )
            )
    if discovery is not None:
        for item in discovery.ideas:
            candidate = _from_discovery(item, memory)
            if candidate.metadata.get("candidate_source") == "market_evidence":
                quality = _market_evidence_quality(candidate, memory)
                candidate = replace(
                    candidate,
                    metadata={
                        **candidate.metadata,
                        "quality_gate_status": (
                            "rejected" if quality.rejection_reason is not None else "accepted"
                        ),
                        "quality_gate_reason": quality.rejection_reason or "passed",
                        "channel_specificity_matches": quality.channel_specificity_matches,
                        "topic_label_quality": quality.topic_label_quality,
                    },
                )
                if quality.rejection_reason is not None:
                    candidate = replace(
                        candidate,
                        status="rejected",
                        rationale=(
                            candidate.rationale
                            + " Rejected because the market evidence did not pass the "
                            "catalog-only recommendation safety gates."
                        ).strip(),
                        metadata={
                            **candidate.metadata,
                            "rejection_reason": quality.rejection_reason,
                        },
                    )
            candidates.append(candidate)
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
    is_market_evidence = idea.metadata.get("source") == "public_youtube_market_evidence"
    candidate_source = "market_evidence" if is_market_evidence else "discovery"
    market_trace_keys = (
        "source",
        "scan_id",
        "cluster_id",
        "source_record_ids",
        "counter_evidence_record_ids",
        "query_ids",
        "channel_ids",
        "content_formats",
        "audience_phrases",
        "interpretation_source",
        "provenance_class",
        "expires_at",
        "contains_derived_market_metrics",
    )
    market_trace = {
        key: idea.metadata[key]
        for key in market_trace_keys
        if is_market_evidence and key in idea.metadata
    }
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
            "candidate_source": candidate_source,
            "discovery_idea_id": idea.idea_id,
            "source_urls": idea.source_urls,
            "provider_rank": idea.metadata.get("provider_rank"),
            "provider_score": provider_score,
            **market_trace,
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
    source_priority = {"manual": 4, "market_evidence": 3, "discovery": 2, "topic_map": 1}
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
    if queue is None or queue.selected_opportunity_id is None:
        return ()
    return tuple(
        TopicReference(
            reference_id=item.opportunity_id,
            text=" ".join((item.topic, item.angle, item.viewer_promise)),
            source="queue",
        )
        for item in queue.opportunities
        if item.opportunity_id == queue.selected_opportunity_id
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


def _episode_coverage_text(episode: Path, *, fallback: str) -> str:
    parts = [fallback]
    input_path = episode / "input.md"
    if input_path.exists():
        try:
            content = input_path.read_text(encoding="utf-8")[:8_000]
        except (OSError, UnicodeError):
            content = ""
        if content.strip():
            parts.append(content)
    return " ".join(dict.fromkeys(part.strip() for part in parts if part.strip()))


def _closest_audience_question(text: str, memory: ChannelMemory) -> str:
    accepted = tuple(item for item in memory.audience_questions if item.status == "accepted")
    if not accepted:
        return ""
    item, similarity = max(
        ((item, topic_similarity(text, item.question)) for item in accepted),
        key=lambda pair: (pair[1], pair[0].question_id),
    )
    return item.question if similarity >= 0.2 else ""


def _market_evidence_quality(
    opportunity: TopicOpportunity, memory: ChannelMemory
) -> _MarketEvidenceQuality:
    specificity_matches, specificity_required = _channel_specificity(opportunity, memory)
    label_quality = _topic_label_quality(opportunity)
    if _is_excluded(opportunity, memory):
        reason = "channel_exclusion"
    else:
        source_count = len(tuple(opportunity.metadata.get("source_record_ids") or ()))
        if source_count < 2:
            reason = "insufficient_source_breadth"
        elif (
            opportunity.metadata.get("interpretation_source") == "deterministic"
            and source_count < 3
        ):
            reason = "thin_deterministic_evidence"
        elif label_quality == "weak":
            reason = "weak_deterministic_label"
        elif _is_explicitly_outside_channel_scope(opportunity):
            reason = "explicitly_outside_channel_scope"
        elif specificity_required and not specificity_matches:
            reason = "insufficient_channel_specificity"
        else:
            reason = None
    return _MarketEvidenceQuality(
        rejection_reason=reason,
        channel_specificity_matches=specificity_matches,
        topic_label_quality=label_quality,
    )


def _market_evidence_rejection_reason(
    opportunity: TopicOpportunity, memory: ChannelMemory
) -> str | None:
    return _market_evidence_quality(opportunity, memory).rejection_reason


def _is_excluded(opportunity: TopicOpportunity, memory: ChannelMemory) -> bool:
    text = _opportunity_scope_text(opportunity)
    normalized = _normalized_topic(text)
    normalized_tokens = set(normalized.split())
    for exclusion in memory.strategy.exclusions:
        target = _normalized_topic(exclusion)
        target_tokens = set(target.split())
        overlap = len(normalized_tokens & target_tokens)
        core_phrase_match = bool(target_tokens) and (
            target_tokens <= normalized_tokens
            or (len(target_tokens) >= 3 and overlap >= 2 and overlap / len(target_tokens) >= 2 / 3)
        )
        if target and (
            target in normalized or core_phrase_match or topic_similarity(text, exclusion) >= 0.7
        ):
            return True
        if target_tokens & {"forex", "trading", "speculation"} and any(
            _contains_term(normalized, alias)
            for alias in ("forex", "trading", "trader", "traders", "stop loss")
        ):
            return True
        if target_tokens & {"crypto", "cryptocurrency"} and any(
            _contains_term(normalized, alias)
            for alias in ("crypto", "cryptocurrency", "bitcoin", "altcoin")
        ):
            return True
    return False


def _topic_label_quality(opportunity: TopicOpportunity) -> str:
    if opportunity.metadata.get("interpretation_source") != "deterministic":
        return "accepted"
    meaningful = tuple(
        token
        for token in _normalized_topic(opportunity.topic).split()
        if token not in _LABEL_NOISE_WORDS and not token.isdigit()
    )
    if len(set(meaningful)) < 4:
        return "weak"
    if meaningful and len(set(meaningful)) / len(meaningful) < 0.65:
        return "weak"
    return "accepted"


def _is_explicitly_outside_channel_scope(opportunity: TopicOpportunity) -> bool:
    normalized = _normalized_topic(_opportunity_scope_text(opportunity))
    return any(
        phrase in normalized
        for phrase in (
            "outside personal cross border finance",
            "outside cross border finance",
            "outside the channel scope",
            "unrelated to the channel",
            "not relevant to the channel",
        )
    )


def _channel_specificity(
    opportunity: TopicOpportunity, memory: ChannelMemory
) -> tuple[tuple[str, ...], bool]:
    strategy_text = _normalized_topic(
        " ".join(
            (
                memory.strategy.channel_promise,
                memory.strategy.target_audience,
                *memory.strategy.content_pillars,
                *getattr(memory.strategy, "priorities", ()),
            )
        )
    )
    candidate_text = _normalized_topic(_opportunity_scope_text(opportunity))
    active_specialized_terms = tuple(
        term for term in _SPECIALIZED_CONTEXT_TERMS if _contains_term(strategy_text, term)
    )
    if active_specialized_terms:
        matches = tuple(
            term for term in _SPECIALIZED_CONTEXT_TERMS if _contains_term(candidate_text, term)
        )
        return tuple(dict.fromkeys(matches)), True

    anchors = tuple(
        token
        for token in _normalized_topic(
            " ".join((memory.strategy.channel_promise, *memory.strategy.content_pillars))
        ).split()
        if len(token) >= 4 and token not in _STRATEGY_ANCHOR_STOP_WORDS
    )
    matches = tuple(token for token in dict.fromkeys(anchors) if token in candidate_text.split())
    return matches, bool(anchors)


def _opportunity_scope_text(opportunity: TopicOpportunity) -> str:
    return " ".join(
        (
            opportunity.topic,
            opportunity.angle,
            opportunity.viewer_tension,
            opportunity.viewer_promise,
            *opportunity.title_directions,
        )
    )


def _contains_term(normalized_text: str, term: str) -> bool:
    normalized_term = _normalized_topic(term)
    if not normalized_term:
        return False
    return f" {normalized_term} " in f" {normalized_text} "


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
