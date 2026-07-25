from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any

from obify.domain.channel_strategy import TopicOpportunity
from obify.domain.market_decisions import (
    MarketOpportunityDecisionArtifact,
    OpportunityCandidateAssessment,
)
from obify.domain.market_evidence import MarketEvidenceMap, TopicCluster
from obify.domain.market_intelligence import (
    MarketAnalysisAccess,
    VideoOpportunityDecision,
)
from obify.domain.market_signals import MarketSignal, MarketSignalSet
from obify.domain.recommendations import NextVideoQueue
from obify.domain.youtube_intelligence import VideoPerformanceSnapshot
from obify.intelligence.channel.channel_memory import ChannelMemory
from obify.intelligence.market.analysis.opportunity_synthesis import (
    SynthesizedMarketOpportunity,
    synthesize_market_opportunities,
)
from obify.intelligence.strategy.opportunity_scoring import (
    TopicReference,
    configured_opportunity_weights,
    score_topic_opportunity,
    topic_similarity,
)
from obify.intelligence.strategy.recommendations import load_episode_topic_references
from obify.storage import ChannelRef


OPPORTUNITY_DECISION_VERSION = "market-opportunity-decision-v1"
DEFAULT_DECISION_WEIGHTS = {
    "channel_fit": 0.35,
    "market_strength": 0.30,
    "evidence_quality": 0.15,
    "performance_affinity": 0.10,
    "feasibility": 0.10,
}


class MarketOpportunityDecisionError(ValueError):
    """Raised when a compliant current market decision cannot be calculated."""


@dataclass(frozen=True)
class MarketOpportunityDecisionOptions:
    shortlist_size: int = 10
    max_candidates: int = 50
    duplicate_threshold: float = 0.82
    cannibalization_review_threshold: float = 0.62
    minimum_confidence: float = 0.55
    minimum_recommendation_margin: float = 0.03
    opportunity_weights: dict[str, float] | None = None


@dataclass(frozen=True)
class MarketOpportunityDecisionResult:
    artifact: MarketOpportunityDecisionArtifact
    queue: NextVideoQueue


def build_market_opportunity_decision(
    channel: ChannelRef,
    memory: ChannelMemory,
    evidence_map: MarketEvidenceMap,
    signal_set: MarketSignalSet,
    *,
    access: MarketAnalysisAccess,
    performance_snapshots: tuple[VideoPerformanceSnapshot, ...] = (),
    existing_queue: NextVideoQueue | None = None,
    additional_references: tuple[TopicReference, ...] = (),
    excluded_opportunity_ids: tuple[str, ...] = (),
    generated_at: str | None = None,
    options: MarketOpportunityDecisionOptions | None = None,
) -> MarketOpportunityDecisionResult:
    """Return an explainable strongest opportunity without selecting it."""

    options = options or MarketOpportunityDecisionOptions()
    _validate_options(options)
    now = _iso_timestamp(generated_at)
    _validate_inputs(channel, evidence_map, signal_set, access=access, generated_at=now)
    synthesized = synthesize_market_opportunities(
        evidence_map,
        signal_set,
        memory=memory,
        generated_at=now,
    )
    excluded_ids = set(excluded_opportunity_ids)
    synthesized = tuple(
        item for item in synthesized if item.opportunity.opportunity_id not in excluded_ids
    )
    if not synthesized:
        raise MarketOpportunityDecisionError("The current evidence map has no topic clusters.")
    references = (
        *load_episode_topic_references(channel),
        *additional_references,
        *_queue_references(existing_queue),
    )
    opportunity_weights = configured_opportunity_weights(options.opportunity_weights)
    scored = [
        _assess_candidate(
            item,
            cluster=_cluster(evidence_map, item.opportunity.metadata["cluster_id"]),
            signals=tuple(
                signal
                for signal in signal_set.signals
                if signal.cluster_id == item.opportunity.metadata["cluster_id"]
            ),
            memory=memory,
            references=references,
            performance_snapshots=performance_snapshots,
            opportunity_weights=opportunity_weights,
            options=options,
        )
        for item in synthesized
    ]
    scored.sort(
        key=lambda item: (
            item[1]["eligibility"] == "rejected",
            -item[1]["overall_score"],
            item[0].opportunity.opportunity_id,
        )
    )
    ranked = tuple(
        _ranked_candidate(item, assessment, rank=index)
        for index, (item, assessment) in enumerate(scored, start=1)
    )
    decision = _decision(
        channel,
        ranked,
        evidence_map=evidence_map,
        signal_set=signal_set,
        memory=memory,
        generated_at=now,
        options=options,
    )
    queue = _queue(
        channel,
        memory,
        ranked,
        decision=decision,
        existing_queue=existing_queue,
        generated_at=now,
        opportunity_weights=opportunity_weights,
        options=options,
        excluded_opportunity_ids=excluded_opportunity_ids,
    )
    artifact = MarketOpportunityDecisionArtifact(
        decision=decision,
        bundles=tuple(item.bundle for item, _opportunity, _assessment in ranked),
        assessments=tuple(assessment for _item, _opportunity, assessment in ranked),
        evidence_map_id=evidence_map.evidence_map_id,
        signal_set_id=signal_set.signal_set_id,
        source_memory_version=memory.memory_version,
        generated_at=now,
        expires_at=decision.expires_at,
        delete_by=signal_set.delete_by,
        analysis_version=OPPORTUNITY_DECISION_VERSION,
        youtube_derived_metrics_approval_id=signal_set.youtube_derived_metrics_approval_id,
        metadata={
            "selection_policy": "explicit",
            "recommended_is_selected": False,
            "decision_weights": DEFAULT_DECISION_WEIGHTS,
            "duplicate_threshold": options.duplicate_threshold,
            "cannibalization_review_threshold": options.cannibalization_review_threshold,
            "minimum_confidence": options.minimum_confidence,
            "minimum_recommendation_margin": options.minimum_recommendation_margin,
            "additional_reference_count": len(additional_references),
            "authorized_performance_snapshot_ids": sorted(
                {
                    snapshot_id
                    for _item, _opportunity, assessment in ranked
                    for snapshot_id in assessment.source_performance_snapshot_ids
                }
            ),
        },
    )
    return MarketOpportunityDecisionResult(artifact=artifact, queue=queue)


def _assess_candidate(
    item: SynthesizedMarketOpportunity,
    *,
    cluster: TopicCluster,
    signals: tuple[MarketSignal, ...],
    memory: ChannelMemory,
    references: tuple[TopicReference, ...],
    performance_snapshots: tuple[VideoPerformanceSnapshot, ...],
    opportunity_weights: dict[str, float],
    options: MarketOpportunityDecisionOptions,
) -> tuple[SynthesizedMarketOpportunity, dict[str, Any]]:
    scored, channel_scorecard = score_topic_opportunity(
        item.opportunity,
        memory=memory,
        references=references,
        weights=opportunity_weights,
        duplicate_threshold=options.duplicate_threshold,
    )
    signal_by_family = {signal.metric_family: signal for signal in signals}
    market_strength = _market_strength(signal_by_family)
    evidence_quality = _signal_value(signal_by_family, "evidence_confidence")
    channel_fit = _mean(
        tuple(
            channel_scorecard.component_scores[key]
            for key in (
                "strategic_fit",
                "audience_demand",
                "packaging_strength",
                "channel_authority",
                "retention_potential",
            )
            if key in channel_scorecard.component_scores
        )
    )
    performance_affinity, performance_ids = _performance_affinity(
        item.opportunity, performance_snapshots
    )
    format_fit = _format_fit(cluster, memory)
    lesson_alignment = min(1.0, len(item.opportunity.applicable_lessons) / 2)
    feasibility = _mean((format_fit, 0.5 + 0.5 * lesson_alignment))
    components = {
        key: round(value, 4)
        for key, value in {
            "channel_fit": channel_fit,
            "market_strength": market_strength,
            "evidence_quality": evidence_quality,
            "performance_affinity": performance_affinity,
            "feasibility": feasibility,
        }.items()
        if value is not None
    }
    weighted = sum(components[key] * DEFAULT_DECISION_WEIGHTS[key] for key in components)
    known_weight = sum(DEFAULT_DECISION_WEIGHTS[key] for key in components)
    base_score = weighted / known_weight if known_weight else 0.0
    saturation = _signal_value(signal_by_family, "saturation") or 0.0
    cannibalization = channel_scorecard.penalties.get("saturation_risk", 0.0)
    penalties = {
        "market_saturation": round(saturation * 0.15, 4),
        "cannibalization": round(cannibalization * 0.15, 4),
    }
    overall = _unit(base_score - sum(penalties.values()))
    signal_coverage = sum(signal.status == "available" for signal in signals) / max(1, len(signals))
    confidence = _unit(
        _mean(
            (
                channel_scorecard.confidence,
                evidence_quality if evidence_quality is not None else 0.0,
                signal_coverage,
            )
        )
        or 0.0
    )
    unknowns = list(channel_scorecard.unknown_factors)
    if performance_affinity is None:
        unknowns.append("authorized_same_window_performance")
    unknowns.extend(
        f"market_signal:{signal.metric_family}"
        for signal in signals
        if signal.status == "insufficient_evidence"
    )
    reasons = [
        f"Channel fit contributes {components.get('channel_fit', 0.0):.3f}.",
        f"Approved market strength contributes {components.get('market_strength', 0.0):.3f}.",
        f"Evidence confidence is {components.get('evidence_quality', 0.0):.3f}.",
        f"Format feasibility is {format_fit:.3f}.",
    ]
    if performance_affinity is not None:
        reasons.append(
            "Authorized same-window performance contributes "
            f"{performance_affinity:.3f} from snapshots {', '.join(performance_ids)}."
        )
    eligibility = "eligible"
    duplicate_of = channel_scorecard.duplicate_of
    if duplicate_of is not None:
        eligibility = "rejected"
        reasons.append(f"Rejected as a duplicate of {duplicate_of}.")
    elif _is_excluded(item.opportunity, memory):
        eligibility = "rejected"
        reasons.append("Rejected because the topic conflicts with a channel exclusion.")
    elif format_fit < 0.5:
        eligibility = "manual_review"
        reasons.append(
            "Creator review is required because current formats do not match preferences."
        )
    elif cannibalization >= options.cannibalization_review_threshold:
        eligibility = "manual_review"
        reasons.append("Creator review is required for possible episode cannibalization.")
    elif confidence < options.minimum_confidence:
        eligibility = "manual_review"
        reasons.append("Creator review is required because decision confidence is limited.")
    elif len(cluster.source_record_ids) < 2:
        eligibility = "manual_review"
        reasons.append(
            "Creator review is required because fewer than two records support the topic."
        )
    return item, {
        "opportunity": scored,
        "eligibility": eligibility,
        "component_scores": components,
        "penalties": penalties,
        "overall_score": round(overall, 4),
        "confidence": round(confidence, 4),
        "reasons": tuple(reasons),
        "unknowns": tuple(dict.fromkeys(unknowns)),
        "source_signal_ids": tuple(sorted(signal.signal_id for signal in signals)),
        "source_performance_snapshot_ids": performance_ids,
        "duplicate_of": duplicate_of,
        "closest_episode_similarity": round(cannibalization, 4),
    }


def _ranked_candidate(
    item: SynthesizedMarketOpportunity,
    assessment: dict[str, Any],
    *,
    rank: int,
) -> tuple[SynthesizedMarketOpportunity, TopicOpportunity, OpportunityCandidateAssessment]:
    typed = OpportunityCandidateAssessment(
        opportunity_id=item.opportunity.opportunity_id,
        bundle_id=item.bundle.bundle_id,
        rank=rank,
        eligibility=assessment["eligibility"],
        component_scores=assessment["component_scores"],
        penalties=assessment["penalties"],
        overall_score=assessment["overall_score"],
        confidence=assessment["confidence"],
        reasons=assessment["reasons"],
        unknowns=assessment["unknowns"],
        source_signal_ids=assessment["source_signal_ids"],
        source_performance_snapshot_ids=assessment["source_performance_snapshot_ids"],
        duplicate_of=assessment["duplicate_of"],
        closest_episode_similarity=assessment["closest_episode_similarity"],
    )
    scored = assessment["opportunity"]
    opportunity = replace(
        scored,
        scores=typed.component_scores,
        overall_score=typed.overall_score,
        confidence=typed.confidence,
        rationale=" ".join(typed.reasons),
        status="rejected" if typed.eligibility == "rejected" else "candidate",
        metadata={
            **scored.metadata,
            "rank": rank,
            "decision_eligibility": typed.eligibility,
            "decision_scorecard": {
                "component_scores": typed.component_scores,
                "penalties": typed.penalties,
                "overall_score": typed.overall_score,
                "confidence": typed.confidence,
                "unknowns": typed.unknowns,
                "reasons": typed.reasons,
            },
        },
    )
    return item, opportunity, typed


def _decision(
    channel: ChannelRef,
    ranked: tuple[
        tuple[SynthesizedMarketOpportunity, TopicOpportunity, OpportunityCandidateAssessment], ...
    ],
    *,
    evidence_map: MarketEvidenceMap,
    signal_set: MarketSignalSet,
    memory: ChannelMemory,
    generated_at: str,
    options: MarketOpportunityDecisionOptions,
) -> VideoOpportunityDecision:
    eligible = tuple(item for item in ranked if item[2].eligibility == "eligible")
    reviewable = tuple(item for item in ranked if item[2].eligibility != "rejected")
    status = "insufficient_evidence"
    winner_bundle_id = None
    alternatives: tuple[str, ...] = ()
    unknowns: tuple[str, ...] = ()
    confidence = None
    rationale = "No market candidate passed the channel-relative safety checks."
    market_evidenced = tuple(
        item
        for item in reviewable
        if "market_strength" in item[2].component_scores
        and "evidence_quality" in item[2].component_scores
    )
    if reviewable and not market_evidenced:
        unknowns = ("approved_market_evidence",)
        rationale = "No candidate has enough approved market evidence for a current decision."
    elif reviewable:
        top = reviewable[0]
        confidence = top[2].confidence
        unknowns = top[2].unknowns
        margin = (
            top[2].overall_score - reviewable[1][2].overall_score if len(reviewable) > 1 else 0.0
        )
        can_recommend = (
            len(eligible) >= 3
            and top in eligible
            and top[2].confidence >= options.minimum_confidence
            and margin >= options.minimum_recommendation_margin
        )
        if can_recommend:
            status = "recommended"
            winner_bundle_id = top[0].bundle.bundle_id
            alternatives = tuple(item[0].bundle.bundle_id for item in eligible[1:3])
            rationale = (
                f"{top[1].topic} is strongest for this channel at "
                f"{top[2].overall_score:.3f}; it leads the next eligible candidate by "
                f"{margin:.3f}. Creator selection is still required."
            )
        else:
            status = "manual_review"
            alternatives = tuple(item[0].bundle.bundle_id for item in reviewable[:3])
            rationale = (
                "Promising channel-relative candidates exist, but confidence, ranking margin, "
                "feasibility, or alternative depth requires creator review."
            )
            if margin < options.minimum_recommendation_margin:
                unknowns = tuple(dict.fromkeys((*unknowns, "ranking_margin")))
            if len(eligible) < 3:
                unknowns = tuple(dict.fromkeys((*unknowns, "credible_alternative_depth")))
    expires_at = min(evidence_map.expires_at, signal_set.expires_at)
    decision_id = _decision_id(
        channel.channel_id,
        evidence_map.evidence_map_id,
        signal_set.signal_set_id,
        memory.memory_version,
        tuple((item[2].opportunity_id, item[2].overall_score) for item in ranked),
        generated_at,
    )
    return VideoOpportunityDecision(
        decision_id=decision_id,
        channel_id=channel.channel_id,
        status=status,
        winner_bundle_id=winner_bundle_id,
        alternative_bundle_ids=alternatives,
        rationale=rationale,
        confidence=confidence,
        unknowns=unknowns,
        generated_at=generated_at,
        expires_at=expires_at,
        analysis_version=OPPORTUNITY_DECISION_VERSION,
        creator_selection_required=True,
    )


def _queue(
    channel: ChannelRef,
    memory: ChannelMemory,
    ranked: tuple[
        tuple[SynthesizedMarketOpportunity, TopicOpportunity, OpportunityCandidateAssessment], ...
    ],
    *,
    decision: VideoOpportunityDecision,
    existing_queue: NextVideoQueue | None,
    generated_at: str,
    opportunity_weights: dict[str, float],
    options: MarketOpportunityDecisionOptions,
    excluded_opportunity_ids: tuple[str, ...],
) -> NextVideoQueue:
    selected_id = (
        existing_queue.selected_opportunity_id
        if existing_queue is not None and existing_queue.selected_opportunity_id
        else memory.selected_opportunity_id
    )
    if selected_id in set(excluded_opportunity_ids):
        selected_id = None
    shortlist_ids = {
        assessment.opportunity_id
        for _item, _opportunity, assessment in ranked
        if assessment.eligibility != "rejected"
    }
    shortlist_ids = set(
        sorted(
            shortlist_ids,
            key=lambda opportunity_id: next(
                assessment.rank
                for _item, _opportunity, assessment in ranked
                if assessment.opportunity_id == opportunity_id
            ),
        )[: options.shortlist_size]
    )
    opportunities = [
        replace(
            opportunity,
            status=(
                "selected"
                if opportunity.opportunity_id == selected_id
                else "shortlisted"
                if opportunity.opportunity_id in shortlist_ids
                else opportunity.status
            ),
        )
        for _item, opportunity, _assessment in ranked[: options.max_candidates]
    ]
    if selected_id and all(item.opportunity_id != selected_id for item in opportunities):
        selected = _selected_opportunity(selected_id, existing_queue, memory)
        if selected is not None:
            opportunities.append(replace(selected, status="selected"))
        else:
            selected_id = None
    return NextVideoQueue(
        channel_id=channel.channel_id,
        opportunities=tuple(opportunities),
        selected_opportunity_id=selected_id,
        source_memory_version=memory.memory_version,
        generated_at=generated_at,
        weights=opportunity_weights,
        metadata={
            "selection_policy": "explicit",
            "market_decision_id": decision.decision_id,
            "market_decision_status": decision.status,
            "strongest_opportunity_id": (
                ranked[0][2].opportunity_id if decision.status == "recommended" else None
            ),
            "recommended_is_selected": False,
            "candidate_count": len(opportunities),
            "shortlisted_count": sum(item.status == "shortlisted" for item in opportunities),
            "duplicate_count": sum(item.status == "rejected" for item in opportunities),
            "creator_selection_required": True,
        },
    )


def _validate_inputs(
    channel: ChannelRef,
    evidence_map: MarketEvidenceMap,
    signal_set: MarketSignalSet,
    *,
    access: MarketAnalysisAccess,
    generated_at: str,
) -> None:
    if evidence_map.channel_id != channel.channel_id or signal_set.channel_id != channel.channel_id:
        raise MarketOpportunityDecisionError("Market decision inputs target another channel.")
    if access.mode != "approved_analytics" or access.approval is None:
        raise MarketOpportunityDecisionError(
            "A strongest-market-opportunity decision requires active approved analytics access."
        )
    if signal_set.youtube_derived_metrics_approval_id != access.approval.approval_id:
        raise MarketOpportunityDecisionError("Market signal approval ID is not currently active.")
    if signal_set.youtube_api_project_id != access.approval.api_project_id:
        raise MarketOpportunityDecisionError("Market signal API project is not currently approved.")
    if signal_set.youtube_policy_version != access.approval.policy_version:
        raise MarketOpportunityDecisionError(
            "Market signal policy version is not currently approved."
        )
    now = _timestamp(generated_at)
    unapproved_families = set(signal_set.metric_families) - set(
        access.approval.approved_metric_families
    )
    if unapproved_families:
        raise MarketOpportunityDecisionError(
            "The active approval no longer permits signal families: "
            + ", ".join(sorted(unapproved_families))
        )
    if now < _timestamp(evidence_map.generated_at):
        raise MarketOpportunityDecisionError("The evidence map is newer than the decision time.")
    if now < _timestamp(signal_set.generated_at):
        raise MarketOpportunityDecisionError("The signal set is newer than the decision time.")
    if now > _timestamp(evidence_map.expires_at):
        raise MarketOpportunityDecisionError("The market evidence map is stale; refresh it first.")
    if now > _timestamp(signal_set.expires_at):
        raise MarketOpportunityDecisionError(
            "The approved market signals are stale; refresh them first."
        )


def _validate_options(options: MarketOpportunityDecisionOptions) -> None:
    if options.shortlist_size < 1:
        raise MarketOpportunityDecisionError("shortlist_size must be at least 1.")
    if options.max_candidates < options.shortlist_size:
        raise MarketOpportunityDecisionError("max_candidates must be at least shortlist_size.")
    if not 0.5 <= options.duplicate_threshold <= 1.0:
        raise MarketOpportunityDecisionError("duplicate_threshold must be between 0.5 and 1.")
    for name, value in (
        ("cannibalization_review_threshold", options.cannibalization_review_threshold),
        ("minimum_confidence", options.minimum_confidence),
        ("minimum_recommendation_margin", options.minimum_recommendation_margin),
    ):
        if not 0.0 <= value <= 1.0:
            raise MarketOpportunityDecisionError(f"{name} must be between 0 and 1.")


def _market_strength(signals: dict[str, MarketSignal]) -> float | None:
    weights = {
        "market_interest": 0.30,
        "breakout": 0.20,
        "persistence": 0.20,
        "whitespace": 0.15,
        "evidence_confidence": 0.15,
    }
    values = {
        family: signal.value
        for family, weight in weights.items()
        if (signal := signals.get(family)) is not None
        and signal.status == "available"
        and signal.value is not None
    }
    if not values:
        return None
    known_weight = sum(weights[family] for family in values)
    return sum(values[family] * weights[family] for family in values) / known_weight


def _signal_value(signals: dict[str, MarketSignal], family: str) -> float | None:
    signal = signals.get(family)
    return signal.value if signal is not None and signal.status == "available" else None


def _performance_affinity(
    opportunity: TopicOpportunity,
    snapshots: tuple[VideoPerformanceSnapshot, ...],
) -> tuple[float | None, tuple[str, ...]]:
    latest: dict[tuple[str, str], VideoPerformanceSnapshot] = {}
    for snapshot in snapshots:
        if snapshot.views is None or snapshot.observation_window == "unknown":
            continue
        key = (snapshot.video_id, snapshot.observation_window)
        current = latest.get(key)
        if current is None or (snapshot.captured_at, snapshot.snapshot_id) > (
            current.captured_at,
            current.snapshot_id,
        ):
            latest[key] = snapshot
    by_window: dict[str, list[VideoPerformanceSnapshot]] = {}
    for snapshot in latest.values():
        by_window.setdefault(snapshot.observation_window, []).append(snapshot)
    cohorts = [items for items in by_window.values() if len(items) >= 3]
    if not cohorts:
        return None, ()
    cohort = max(cohorts, key=lambda items: (len(items), items[0].observation_window))
    text = " ".join((opportunity.topic, opportunity.angle, opportunity.viewer_promise))
    related = [
        (snapshot, topic_similarity(text, snapshot.title)) for snapshot in cohort if snapshot.title
    ]
    related = [(snapshot, similarity) for snapshot, similarity in related if similarity >= 0.2]
    if not related:
        return None, ()
    ordered_views = sorted(float(snapshot.views or 0) for snapshot in cohort)
    best_snapshot, similarity = max(
        related,
        key=lambda item: (
            _percentile(float(item[0].views or 0), ordered_views) * item[1],
            item[0].snapshot_id,
        ),
    )
    score = _mean((_percentile(float(best_snapshot.views or 0), ordered_views), similarity))
    return score, (best_snapshot.snapshot_id,)


def _format_fit(cluster: TopicCluster, memory: ChannelMemory) -> float:
    preferred = {_normalized_format(item) for item in memory.strategy.preferred_formats}
    if not preferred:
        return 1.0
    present = {_normalized_format(item) for item in cluster.content_formats}
    return 1.0 if preferred & present else 0.25


def _normalized_format(value: str) -> str:
    normalized = value.casefold().replace("-", "_").replace(" ", "_")
    aliases = {
        "short": "short_form",
        "shorts": "short_form",
        "short_duration_candidate": "short_form",
        "long": "long_form",
        "video": "long_form",
    }
    return aliases.get(normalized, normalized)


def _is_excluded(opportunity: TopicOpportunity, memory: ChannelMemory) -> bool:
    text = " ".join((opportunity.topic, opportunity.angle, opportunity.viewer_promise))
    normalized = _normalized_text(text)
    for exclusion in memory.strategy.exclusions:
        target = _normalized_text(exclusion)
        if target and (target in normalized or topic_similarity(text, exclusion) >= 0.7):
            return True
    return False


def _selected_opportunity(
    selected_id: str,
    existing_queue: NextVideoQueue | None,
    memory: ChannelMemory,
) -> TopicOpportunity | None:
    sources = (
        *(existing_queue.opportunities if existing_queue is not None else ()),
        *memory.opportunities,
    )
    return next((item for item in sources if item.opportunity_id == selected_id), None)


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


def _cluster(evidence_map: MarketEvidenceMap, cluster_id: str) -> TopicCluster:
    return next(cluster for cluster in evidence_map.clusters if cluster.cluster_id == cluster_id)


def _decision_id(
    channel_id: str,
    evidence_map_id: str,
    signal_set_id: str,
    memory_version: str,
    scores: tuple[tuple[str, float], ...],
    generated_at: str,
) -> str:
    payload = "|".join(
        (
            channel_id,
            evidence_map_id,
            signal_set_id,
            memory_version,
            *(f"{opportunity_id}:{score:.4f}" for opportunity_id, score in scores),
            generated_at,
        )
    )
    return f"market-decision-{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]}"


def _percentile(value: float, ordered: list[float]) -> float:
    if len(ordered) <= 1:
        return 0.5
    lower = sum(item < value for item in ordered)
    equal = sum(item == value for item in ordered)
    return (lower + max(0, equal - 1) / 2) / (len(ordered) - 1)


def _mean(values: tuple[float, ...]) -> float | None:
    return sum(values) / len(values) if values else None


def _unit(value: float) -> float:
    return max(0.0, min(1.0, value))


def _normalized_text(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def _iso_timestamp(value: str | None) -> str:
    if value is None:
        return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    return _timestamp(value).isoformat().replace("+00:00", "Z")


def _timestamp(value: str) -> datetime:
    candidate = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise MarketOpportunityDecisionError("generated_at must use ISO 8601") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)
