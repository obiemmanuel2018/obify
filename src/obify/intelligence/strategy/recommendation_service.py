from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from obify.domain.market_evidence import MarketEvidenceMap
from obify.domain.market_intelligence import MarketAnalysisAccess
from obify.domain.market_signals import MarketSignalSet
from obify.domain.recommendations import NextVideoQueue
from obify.domain.youtube_intelligence import VideoPerformanceSnapshot
from obify.intelligence.channel.channel_memory import ChannelMemory
from obify.intelligence.market.analysis.channel_grounding import build_own_channel_grounding
from obify.intelligence.market.analysis.decision_store import (
    load_market_opportunity_decision,
    write_market_opportunity_decision,
)
from obify.intelligence.market.analysis.discovery_adapter import evidence_map_to_discovery_result
from obify.intelligence.market.analysis.opportunity_decision import (
    MarketOpportunityDecisionError,
    MarketOpportunityDecisionOptions,
    build_market_opportunity_decision,
)
from obify.intelligence.market.collection.store import load_market_catalog
from obify.intelligence.strategy.creator_backlog import (
    CreatorVideoBacklog,
    load_creator_video_backlog,
)
from obify.intelligence.strategy.opportunity_scoring import TopicReference
from obify.intelligence.strategy.owner_performance import (
    OwnerPerformanceProfile,
    apply_owner_performance_to_queue,
    build_owner_performance_profile,
)
from obify.intelligence.strategy.recommendation_queue import (
    load_next_video_queue,
    write_next_video_queue,
)
from obify.intelligence.strategy.recommendations import (
    RecommendationOptions,
    build_next_video_recommendations,
    load_episode_topic_references,
)
from obify.storage import ChannelRef


@dataclass(frozen=True)
class ChannelRecommendationResult:
    queue: NextVideoQueue
    mode: str
    decision_artifact: object | None = None
    decision_path: Path | None = None
    reused: bool = False


def build_channel_recommendations(
    channel: ChannelRef,
    memory: ChannelMemory,
    *,
    evidence_map: MarketEvidenceMap | None,
    signal_set: MarketSignalSet | None,
    access: MarketAnalysisAccess,
    performance_snapshots: Iterable[VideoPerformanceSnapshot] = (),
    owner_geography=None,
    discovery=None,
    market: bool = True,
    generated_at: str | None = None,
    options: RecommendationOptions | None = None,
) -> ChannelRecommendationResult:
    """Build and persist one channel queue from explicit intelligence inputs."""

    options = options or RecommendationOptions()
    performance_snapshots = tuple(performance_snapshots)
    owner_profile = build_owner_performance_profile(
        performance_snapshots,
        geography=owner_geography,
    )
    existing = load_next_video_queue(channel)
    episode_references = load_episode_topic_references(channel)
    backlog = load_creator_video_backlog(channel)
    backlog_references = _backlog_references(backlog)
    excluded_ids = tuple(item.opportunity_id for item in backlog.items) if backlog else ()
    fingerprint = _input_fingerprint(
        memory,
        evidence_map=evidence_map if market else None,
        signal_set=signal_set if market else None,
        access=access,
        options=options,
        episode_references=episode_references,
        backlog=backlog,
        owner_profile=owner_profile,
    )
    if existing is not None and existing.metadata.get("input_fingerprint") == fingerprint:
        mode = str(existing.metadata.get("recommendation_mode") or "standard")
        return ChannelRecommendationResult(
            queue=existing,
            mode=mode,
            decision_artifact=load_market_opportunity_decision(channel),
            reused=True,
        )

    decision_artifact = None
    decision_path = None
    mode = "standard"
    if market and (evidence_map is not None or signal_set is not None):
        if evidence_map is None:
            raise MarketOpportunityDecisionError(
                "Approved market signals exist without a current evidence map."
            )
        catalog = load_market_catalog(channel, evidence_map.scan_id)
        if signal_set is None:
            if catalog is None:
                raise MarketOpportunityDecisionError(
                    f"The catalog for evidence scan {evidence_map.scan_id} is missing."
                )
            grounding = build_own_channel_grounding(catalog)
            as_of = _timestamp(generated_at)
            if _timestamp(evidence_map.expires_at) <= as_of:
                raise MarketOpportunityDecisionError("The market evidence map is expired.")
            queue = build_next_video_recommendations(
                channel,
                memory,
                discovery=evidence_map_to_discovery_result(evidence_map, catalog=catalog),
                existing_queue=existing,
                additional_references=(*grounding.references, *backlog_references),
                excluded_opportunity_ids=excluded_ids,
                options=options,
            )
            mode = "catalog_qualitative"
        else:
            grounding = build_own_channel_grounding(catalog) if catalog is not None else None
            result = build_market_opportunity_decision(
                channel,
                memory,
                evidence_map,
                signal_set,
                access=access,
                performance_snapshots=(),
                existing_queue=existing,
                additional_references=(
                    *(grounding.references if grounding is not None else ()),
                    *backlog_references,
                ),
                excluded_opportunity_ids=excluded_ids,
                generated_at=generated_at,
                options=MarketOpportunityDecisionOptions(
                    shortlist_size=options.shortlist_size,
                    max_candidates=options.max_candidates,
                    duplicate_threshold=options.duplicate_threshold,
                    opportunity_weights=options.weights,
                ),
            )
            queue = result.queue
            if grounding is not None:
                queue = replace(
                    queue,
                    metadata={
                        **queue.metadata,
                        "own_channel_id": grounding.own_channel_id,
                        "own_channel_catalog_grounded": grounding.grounded,
                        "own_channel_video_count": len(grounding.video_ids),
                        "own_channel_reference_count": len(grounding.references),
                        "own_channel_grounding_warnings": grounding.warnings,
                    },
                )
            decision_artifact = result.artifact
            mode = "approved_market_signals"
    else:
        queue = build_next_video_recommendations(
            channel,
            memory,
            discovery=discovery,
            existing_queue=existing,
            additional_references=backlog_references,
            excluded_opportunity_ids=excluded_ids,
            options=options,
        )

    queue = apply_owner_performance_to_queue(
        queue,
        owner_profile,
        shortlist_size=options.shortlist_size,
    )
    if mode == "catalog_qualitative":
        queue = _qualitative_metadata(queue, evidence_map=evidence_map, grounding=grounding)
    if decision_artifact is not None:
        eligible = tuple(
            item
            for item in queue.opportunities
            if item.status in {"shortlisted", "selected"}
        )
        adjusted_leader = eligible[0] if eligible else None
        owner_adjusted = bool(queue.metadata.get("owner_performance_applied_count"))
        decision_artifact = replace(
            decision_artifact,
            metadata={
                **decision_artifact.metadata,
                "owner_performance_profile_id": owner_profile.profile_id,
                "owner_performance_formula_version": owner_profile.formula_version,
                "owner_performance_snapshot_ids": owner_profile.source_snapshot_ids,
                "owner_adjusted_queue_ranking": owner_adjusted,
                "owner_adjusted_top_opportunity_id": (
                    adjusted_leader.opportunity_id if adjusted_leader is not None else None
                ),
            },
        )
        decision_path = write_market_opportunity_decision(channel, decision_artifact)
        queue = replace(
            queue,
            metadata={
                **queue.metadata,
                "market_decision_precedes_owner_adjustment": True,
                "strongest_opportunity_id": (
                    adjusted_leader.opportunity_id
                    if adjusted_leader is not None
                    and decision_artifact.decision.status == "recommended"
                    else None
                ),
            },
        )

    queue = replace(
        queue,
        metadata={
            **queue.metadata,
            "input_fingerprint": fingerprint,
            "recommendation_mode": mode,
        },
    )
    persisted = write_next_video_queue(
        channel,
        queue,
        expected_version=existing.document_version if existing else 0,
    )
    return ChannelRecommendationResult(
        queue=persisted,
        mode=mode,
        decision_artifact=decision_artifact,
        decision_path=decision_path,
    )


def _qualitative_metadata(queue, *, evidence_map, grounding):
    eligible = tuple(item for item in queue.opportunities if item.status == "shortlisted")
    leader = eligible[0] if eligible else None
    runner_up = eligible[1] if len(eligible) > 1 else None
    margin = (
        round((leader.overall_score or 0) - (runner_up.overall_score or 0), 4)
        if leader is not None and runner_up is not None
        else None
    )
    status = (
        "recommended"
        if leader is not None
        and len(eligible) >= 3
        and (leader.confidence or 0) >= 0.55
        and margin is not None
        and margin >= 0.03
        else "manual_review"
    )
    return replace(
        queue,
        metadata={
            **queue.metadata,
            "recommendation_mode": "catalog_qualitative",
            "evidence_map_id": evidence_map.evidence_map_id,
            "scan_id": evidence_map.scan_id,
            "contains_derived_market_metrics": False,
            "creator_selection_required": True,
            "qualitative_decision_status": status,
            "qualitative_top_candidate_id": leader.opportunity_id if leader else None,
            "strongest_opportunity_id": (
                leader.opportunity_id if leader is not None and status == "recommended" else None
            ),
            "ranking_margin": margin,
            "own_channel_id": grounding.own_channel_id,
            "own_channel_catalog_grounded": grounding.grounded,
            "own_channel_video_count": len(grounding.video_ids),
            "own_channel_reference_count": len(grounding.references),
            "own_channel_grounding_warnings": grounding.warnings,
        },
    )


def _input_fingerprint(
    memory,
    *,
    evidence_map,
    signal_set,
    access,
    options,
    episode_references: tuple[TopicReference, ...],
    backlog: CreatorVideoBacklog | None,
    owner_profile: OwnerPerformanceProfile,
) -> str:
    material = {
        "memory_version": memory.memory_version,
        "evidence_map_id": evidence_map.evidence_map_id if evidence_map else None,
        "signal_set_id": signal_set.signal_set_id if signal_set else None,
        "analysis_mode": access.mode,
        "approval_id": access.approval.approval_id if access.approval else None,
        "options": asdict(options),
        "episode_references": tuple(
            {
                "reference_id": item.reference_id,
                "text": item.text,
                "coverage_text": item.coverage_text,
            }
            for item in episode_references
        ),
        "creator_backlog": asdict(backlog) if backlog is not None else None,
        "owner_performance_profile_id": owner_profile.profile_id,
        "owner_performance_formula_version": owner_profile.formula_version,
    }
    encoded = json.dumps(material, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _backlog_references(backlog: CreatorVideoBacklog | None) -> tuple[TopicReference, ...]:
    if backlog is None:
        return ()
    return tuple(
        TopicReference(
            reference_id=f"backlog:{item.opportunity_id}",
            text=item.starting_title,
            source="creator_backlog",
            coverage_text=" ".join((item.topic, item.starting_title, item.viewer_promise)),
        )
        for item in backlog.items
    )


def _timestamp(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
