from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, replace
from datetime import datetime, timezone
from typing import Any

from obify.domain.channel_strategy import EpisodeStrategyBrief, TopicOpportunity
from obify.domain.market_creative import MarketCreativeStrategy, MarketReferenceLead
from obify.domain.market_decisions import MarketOpportunityDecisionArtifact
from obify.domain.market_evidence import MarketEvidenceMap


MARKET_CREATIVE_STRATEGY_VERSION = "market-creative-strategy-v1"
MARKET_CANDIDATE_SOURCE = "public_youtube_market_decision"


class MarketCreativeStrategyError(ValueError):
    """Raised when selected market evidence is stale, mismatched, or unsafe to use."""


def is_market_opportunity(opportunity: TopicOpportunity) -> bool:
    return opportunity.metadata.get("candidate_source") == MARKET_CANDIDATE_SOURCE


def build_market_creative_strategy(
    opportunity: TopicOpportunity,
    artifact: MarketOpportunityDecisionArtifact,
    evidence_map: MarketEvidenceMap,
    *,
    expected_decision_id: str | None = None,
    as_of: str | None = None,
) -> MarketCreativeStrategy:
    """Build the common creative contract for one explicitly selected bundle."""

    if not is_market_opportunity(opportunity):
        raise MarketCreativeStrategyError("The selected opportunity is not market-derived.")
    if opportunity.status != "selected":
        raise MarketCreativeStrategyError(
            "Market creative strategy requires an explicitly selected opportunity."
        )
    decision = artifact.decision
    if decision.status == "insufficient_evidence":
        raise MarketCreativeStrategyError(
            "An insufficient-evidence market decision cannot enter production."
        )
    if decision.channel_id != evidence_map.channel_id:
        raise MarketCreativeStrategyError(
            "The selected decision and evidence map target different channels."
        )
    if expected_decision_id and decision.decision_id != expected_decision_id:
        raise MarketCreativeStrategyError(
            "The selected queue references another market decision; rerun strategy recommend."
        )
    if artifact.evidence_map_id != evidence_map.evidence_map_id:
        raise MarketCreativeStrategyError(
            "The current evidence map differs from the selected decision; rerun strategy recommend."
        )
    now = _timestamp(as_of) if as_of else datetime.now(timezone.utc)
    if now > _timestamp(artifact.expires_at) or now > _timestamp(evidence_map.expires_at):
        raise MarketCreativeStrategyError(
            "Selected market evidence is stale; refresh market intelligence before production."
        )
    if now < _timestamp(evidence_map.generated_at):
        raise MarketCreativeStrategyError("The evidence map is newer than the requested time.")
    if now < _timestamp(artifact.generated_at):
        raise MarketCreativeStrategyError("Selected market decision is newer than the requested time.")
    assessment = next(
        (
            item
            for item in artifact.assessments
            if item.opportunity_id == opportunity.opportunity_id
        ),
        None,
    )
    if assessment is None:
        raise MarketCreativeStrategyError(
            "The selected opportunity is absent from the current market decision."
        )
    if assessment.eligibility == "rejected":
        raise MarketCreativeStrategyError("A rejected market opportunity cannot enter production.")
    bundle = next(
        (item for item in artifact.bundles if item.bundle_id == assessment.bundle_id),
        None,
    )
    if bundle is None or bundle.opportunity_id != opportunity.opportunity_id:
        raise MarketCreativeStrategyError("The selected opportunity evidence bundle is missing.")
    if (
        bundle.youtube_derived_metrics_approval_id
        != artifact.youtube_derived_metrics_approval_id
    ):
        raise MarketCreativeStrategyError("The selected bundle approval provenance differs.")
    configured_bundle_id = str(opportunity.metadata.get("bundle_id") or "")
    if configured_bundle_id and configured_bundle_id != bundle.bundle_id:
        raise MarketCreativeStrategyError("The selected opportunity references another bundle.")
    cluster_id = str(opportunity.metadata.get("cluster_id") or "")
    cluster = next(
        (item for item in evidence_map.clusters if item.cluster_id == cluster_id),
        None,
    )
    if cluster is None:
        raise MarketCreativeStrategyError("The selected opportunity topic cluster is missing.")
    items = {item.record_id: item for item in evidence_map.evidence_items}
    reference_ids = tuple(
        dict.fromkeys((*cluster.source_record_ids, *cluster.counter_evidence_record_ids))
    )
    if set(reference_ids) - set(items):
        raise MarketCreativeStrategyError("The selected cluster references missing public records.")
    if set(reference_ids) - set(bundle.source_record_ids):
        raise MarketCreativeStrategyError(
            "The selected evidence bundle does not cover the cluster references."
        )
    support_ids = set(cluster.source_record_ids)
    references = tuple(
        MarketReferenceLead(
            record_id=record_id,
            source_url=items[record_id].source_url,
            evidence_role="support" if record_id in support_ids else "counter_evidence",
            content_format=items[record_id].content_format,
            title_fingerprint=_text_fingerprint(items[record_id].title),
        )
        for record_id in reference_ids
    )
    differentiation = _unique(
        (
            opportunity.click_trigger,
            opportunity.viewer_tension,
            *bundle.creative_judgments,
            "Build an original channel-specific angle that resolves an audience need left open "
            "by the current public coverage.",
        )
    )
    strategy_id = _strategy_id(
        decision.decision_id,
        bundle.bundle_id,
        opportunity.opportunity_id,
        tuple(item.record_id for item in references),
    )
    return MarketCreativeStrategy(
        strategy_id=strategy_id,
        market_decision_id=decision.decision_id,
        evidence_bundle_id=bundle.bundle_id,
        opportunity_id=opportunity.opportunity_id,
        cluster_id=cluster.cluster_id,
        references=references,
        market_facts=bundle.facts,
        market_inferences=bundle.inferences,
        counter_evidence=bundle.counter_evidence,
        differentiation_requirements=differentiation,
        research_requirements=(
            "Treat public YouTube references as discovery leads, not factual script evidence.",
            "Independently verify every factual claim with appropriate primary or authoritative sources.",
            "Investigate counter-evidence and document unresolved uncertainty.",
            "Do not cite an Obify-derived market signal as proof of the episode's factual claims.",
        ),
        script_requirements=_unique(
            (
                opportunity.viewer_promise,
                opportunity.opening_contract,
                *opportunity.applicable_lessons,
                "Use only independently verified claims in narration.",
            )
        ),
        retention_requirements=_unique(
            (
                opportunity.opening_contract,
                *opportunity.retention_spine,
                opportunity.payoff,
            )
        ),
        visual_requirements=_unique(
            (
                *opportunity.visual_proof_opportunities,
                "Create original explanatory visuals; do not recreate competitor thumbnails, "
                "frames, compositions, or branding.",
            )
        ),
        packaging_requirements=_unique(
            (
                *opportunity.title_directions,
                opportunity.title_thumbnail_relationship,
                "Express the selected promise in original wording and original thumbnail composition.",
            )
        ),
        no_copying_rules=(
            "Do not copy or closely paraphrase public source titles.",
            "Do not reproduce source descriptions, scripts, thumbnail layouts, or visual branding.",
            "Do not present source-channel performance as this channel's expected outcome.",
            "Use reference videos to understand coverage and gaps, not as creative templates.",
        ),
        review_checks=(
            "All factual claims are independently source-grounded.",
            "The final angle clearly differs from current public coverage.",
            "The final title is not an exact normalized match for a reference title.",
            "Visuals and thumbnail direction are original rather than source imitations.",
            "Counter-evidence and material uncertainty are represented honestly.",
        ),
        generated_at=artifact.generated_at,
        expires_at=min(artifact.expires_at, evidence_map.expires_at),
        analysis_version=MARKET_CREATIVE_STRATEGY_VERSION,
        youtube_derived_metrics_approval_id=artifact.youtube_derived_metrics_approval_id,
        creator_selection_required=True,
    )


def apply_market_creative_strategy(
    brief: EpisodeStrategyBrief,
    market: MarketCreativeStrategy,
) -> EpisodeStrategyBrief:
    """Attach the market contract to the existing authoritative episode brief."""

    if brief.opportunity_id != market.opportunity_id:
        raise MarketCreativeStrategyError("Episode and market creative opportunities differ.")
    payload = market_creative_strategy_payload(market)
    market_constraints = (
        *market.research_requirements,
        *market.no_copying_rules,
    )
    return replace(
        brief,
        constraints=_unique((*brief.constraints, *market_constraints)),
        risks=_unique((*brief.risks, *market.counter_evidence)),
        metadata={
            **brief.metadata,
            "market_creative_strategy": payload,
            "market_strategy_id": market.strategy_id,
            "market_decision_id": market.market_decision_id,
            "market_evidence_bundle_id": market.evidence_bundle_id,
            "market_evidence_expires_at": market.expires_at,
            "no_copying_required": True,
        },
    )


def market_creative_strategy_payload(market: MarketCreativeStrategy) -> dict[str, Any]:
    return asdict(market)


def normalized_title_fingerprint(value: str) -> str:
    return _text_fingerprint(value)


def _text_fingerprint(value: str) -> str:
    normalized = " ".join(re.findall(r"[a-z0-9]+", value.casefold()))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _strategy_id(
    decision_id: str,
    bundle_id: str,
    opportunity_id: str,
    record_ids: tuple[str, ...],
) -> str:
    payload = "|".join((decision_id, bundle_id, opportunity_id, *record_ids))
    return f"market-creative-{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]}"


def _unique(values: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            text
            for value in values
            if (text := " ".join(str(value or "").split()).strip())
        )
    )


def _timestamp(value: str | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    candidate = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise MarketCreativeStrategyError("market creative as_of must use ISO 8601") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)
