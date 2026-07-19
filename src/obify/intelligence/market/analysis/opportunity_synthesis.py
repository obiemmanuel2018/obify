from __future__ import annotations

import hashlib
from dataclasses import dataclass

from obify.domain.channel_strategy import TopicOpportunity
from obify.domain.market_evidence import MarketEvidenceMap, TopicCluster
from obify.domain.market_intelligence import OpportunityEvidenceBundle
from obify.domain.market_signals import MarketSignal, MarketSignalSet
from obify.intelligence.channel.channel_memory import ChannelMemory
from obify.intelligence.strategy.opportunity_scoring import topic_similarity


OPPORTUNITY_SYNTHESIS_VERSION = "market-opportunity-synthesis-v1"


class MarketOpportunitySynthesisError(ValueError):
    """Raised when market evidence cannot be converted into safe candidates."""


@dataclass(frozen=True)
class SynthesizedMarketOpportunity:
    opportunity: TopicOpportunity
    bundle: OpportunityEvidenceBundle


def synthesize_market_opportunities(
    evidence_map: MarketEvidenceMap,
    signal_set: MarketSignalSet,
    *,
    memory: ChannelMemory,
    generated_at: str,
) -> tuple[SynthesizedMarketOpportunity, ...]:
    """Convert current clusters into source-linked channel-relative candidates."""

    _validate_sources(evidence_map, signal_set)
    signals_by_cluster: dict[str, list[MarketSignal]] = {}
    for signal in signal_set.signals:
        signals_by_cluster.setdefault(signal.cluster_id, []).append(signal)
    return tuple(
        _synthesize_cluster(
            cluster,
            signals=tuple(signals_by_cluster.get(cluster.cluster_id, ())),
            memory=memory,
            evidence_map=evidence_map,
            generated_at=generated_at,
        )
        for cluster in evidence_map.clusters
    )


def _synthesize_cluster(
    cluster: TopicCluster,
    *,
    signals: tuple[MarketSignal, ...],
    memory: ChannelMemory,
    evidence_map: MarketEvidenceMap,
    generated_at: str,
) -> SynthesizedMarketOpportunity:
    opportunity_id = f"market-{cluster.cluster_id}"
    signal_ids = tuple(sorted(signal.signal_id for signal in signals))
    applicable_lessons = _applicable_lessons(cluster, memory)
    audience_question = _audience_question(cluster, memory)
    preferred_format = _preferred_format(cluster, memory)
    constraints = tuple(
        dict.fromkeys(
            (
                *(
                    (f"Use a channel-preferred {preferred_format} format.",)
                    if preferred_format
                    else ()
                ),
                *tuple(
                    str(item)
                    for item in memory.strategy.metadata.get("production_constraints", ())
                    if isinstance(item, str) and item.strip()
                ),
            )
        )
    )
    risks = _risks(signals, cluster)
    bundle_id = _bundle_id(
        opportunity_id,
        evidence_map.evidence_map_id,
        signal_ids,
        memory.memory_version,
        generated_at,
    )
    facts = (
        f"Support records: {len(cluster.source_record_ids)}.",
        f"Independent public channels represented: {len(cluster.channel_ids)}.",
        f"Query intents represented: {len(cluster.query_ids)}.",
        f"Counter-evidence records: {len(cluster.counter_evidence_record_ids)}.",
    )
    available = tuple(signal for signal in signals if signal.status == "available")
    inferences = (
        f"Topic cluster: {cluster.label}.",
        cluster.summary,
        *tuple(
            f"{signal.metric_family}: {signal.value:.3f} ({signal.interpretation})"
            for signal in available
            if signal.value is not None
        ),
    )
    creative_judgments = (
        f"Serve {memory.strategy.target_audience or 'the channel audience'} through "
        f"the angle: {cluster.summary}",
        f"Differentiate around: {_differentiation(cluster)}",
    )
    bundle = OpportunityEvidenceBundle(
        bundle_id=bundle_id,
        opportunity_id=opportunity_id,
        source_record_ids=tuple(
            dict.fromkeys((*cluster.source_record_ids, *cluster.counter_evidence_record_ids))
        ),
        facts=facts,
        inferences=inferences,
        creative_judgments=creative_judgments,
        counter_evidence=(
            f"{len(cluster.counter_evidence_record_ids)} related records do not support this cluster.",
            *risks,
        ),
        generated_at=generated_at,
        expires_at=min(
            (evidence_map.expires_at, *(signal.expires_at for signal in signals))
        ),
        analysis_version=OPPORTUNITY_SYNTHESIS_VERSION,
        youtube_derived_metrics_approval_id=(
            signals[0].youtube_derived_metrics_approval_id if signals else None
        ),
    )
    opportunity = TopicOpportunity(
        opportunity_id=opportunity_id,
        topic=cluster.label,
        angle=cluster.summary,
        audience_question=audience_question,
        target_viewer=memory.strategy.target_audience,
        viewer_tension=(
            audience_question
            or (cluster.audience_phrases[0] if cluster.audience_phrases else cluster.summary)
        ),
        viewer_promise=_viewer_promise(cluster, memory),
        click_trigger=_differentiation(cluster),
        payoff=f"Resolve the practical meaning of {cluster.label} for the target viewer.",
        title_directions=(cluster.label,),
        opening_contract=f"Show why {cluster.label} matters now without copying source packaging.",
        retention_spine=(
            "Establish the viewer problem and stakes.",
            "Trace the evidence and competing explanations.",
            "Deliver a channel-specific practical conclusion.",
        ),
        must_cover_evidence=cluster.source_record_ids,
        visual_proof_opportunities=tuple(
            f"Visualize evidence from {record_id}." for record_id in cluster.source_record_ids[:3]
        ),
        risks=risks,
        constraints=constraints,
        applicable_lessons=applicable_lessons,
        evidence_ids=(bundle_id, *cluster.source_record_ids, *signal_ids),
        metadata={
            "candidate_source": "public_youtube_market_decision",
            "cluster_id": cluster.cluster_id,
            "evidence_map_id": evidence_map.evidence_map_id,
            "bundle_id": bundle_id,
            "signal_ids": signal_ids,
            "content_formats": cluster.content_formats,
            "source_record_count": len(cluster.source_record_ids),
            "query_count": len(cluster.query_ids),
            "channel_count": len(cluster.channel_ids),
            "counter_evidence_count": len(cluster.counter_evidence_record_ids),
            "interpretation_source": cluster.interpretation_source,
            "creator_selection_required": True,
            "no_copying_boundary": True,
        },
    )
    return SynthesizedMarketOpportunity(opportunity=opportunity, bundle=bundle)


def _validate_sources(evidence_map: MarketEvidenceMap, signal_set: MarketSignalSet) -> None:
    if signal_set.channel_id != evidence_map.channel_id:
        raise MarketOpportunitySynthesisError("Market signal and evidence-map channels differ.")
    if signal_set.scan_id != evidence_map.scan_id:
        raise MarketOpportunitySynthesisError("Market signal and evidence-map scans differ.")
    if signal_set.evidence_map_id != evidence_map.evidence_map_id:
        raise MarketOpportunitySynthesisError("Market signal set belongs to another evidence map.")
    known_clusters = {cluster.cluster_id for cluster in evidence_map.clusters}
    if {signal.cluster_id for signal in signal_set.signals} - known_clusters:
        raise MarketOpportunitySynthesisError("Market signals reference unknown topic clusters.")


def _applicable_lessons(cluster: TopicCluster, memory: ChannelMemory) -> tuple[str, ...]:
    text = " ".join((cluster.label, cluster.summary, *cluster.audience_phrases))
    lessons: list[str] = []
    for item in memory.strategy_lessons:
        if item.status != "accepted":
            continue
        applies = " ".join(item.applies_to)
        if not applies or topic_similarity(text, applies) >= 0.2:
            lessons.append(item.lesson_id)
    lessons.extend(
        item.lesson_id
        for item in memory.retention_lessons
        if item.status == "accepted"
        and (not item.applies_to or topic_similarity(text, " ".join(item.applies_to)) >= 0.2)
    )
    lessons.extend(
        item.pattern_id for item in memory.packaging_patterns if item.status == "accepted"
    )
    return tuple(dict.fromkeys(lessons))


def _audience_question(cluster: TopicCluster, memory: ChannelMemory) -> str:
    accepted = tuple(item for item in memory.audience_questions if item.status == "accepted")
    if not accepted:
        return cluster.audience_phrases[0] if cluster.audience_phrases else ""
    text = " ".join((cluster.label, cluster.summary, *cluster.audience_phrases))
    question, similarity = max(
        ((item.question, topic_similarity(text, item.question)) for item in accepted),
        key=lambda pair: (pair[1], pair[0]),
    )
    return question if similarity >= 0.2 else (
        cluster.audience_phrases[0] if cluster.audience_phrases else ""
    )


def _preferred_format(cluster: TopicCluster, memory: ChannelMemory) -> str:
    preferred = set(memory.strategy.preferred_formats)
    return next((item for item in cluster.content_formats if item in preferred), "")


def _viewer_promise(cluster: TopicCluster, memory: ChannelMemory) -> str:
    audience = memory.strategy.target_audience or "the target viewer"
    return f"Explain {cluster.label} clearly and show what {audience} should understand or do."


def _differentiation(cluster: TopicCluster) -> str:
    if cluster.audience_phrases:
        return cluster.audience_phrases[0]
    return "the unresolved viewer consequence rather than existing source packaging"


def _risks(signals: tuple[MarketSignal, ...], cluster: TopicCluster) -> tuple[str, ...]:
    risks = []
    by_family = {signal.metric_family: signal for signal in signals}
    saturation = by_family.get("saturation")
    if saturation is not None and saturation.value is not None and saturation.value >= 0.7:
        risks.append("Current catalog coverage is highly saturated.")
    if any(signal.status == "insufficient_evidence" for signal in signals):
        risks.append("One or more approved diagnostics has insufficient evidence.")
    if len(cluster.channel_ids) < 2:
        risks.append("Evidence is concentrated in one public channel.")
    return tuple(risks)


def _bundle_id(
    opportunity_id: str,
    evidence_map_id: str,
    signal_ids: tuple[str, ...],
    memory_version: str,
    generated_at: str,
) -> str:
    value = "|".join(
        (opportunity_id, evidence_map_id, *signal_ids, memory_version, generated_at)
    )
    return f"opportunity-bundle-{hashlib.sha256(value.encode('utf-8')).hexdigest()[:16]}"
