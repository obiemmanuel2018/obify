from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from obify.agents import (
    AgentContractError,
    AgentInput,
    CreativeAgent,
    agent_trace_metadata,
    build_agent_creative_brief,
    validated_intent,
)
from obify.agents.runtime import run_agent_with_timeout
from obify.agents.structured_outputs import OpportunityStrategistIntentOutput
from obify.domain import NextVideoQueue, TopicOpportunity
from obify.domain.market_evidence import MarketEvidenceMap, MarketEvidenceItem, TopicCluster
from obify.domain.opportunity_preview import (
    OpportunityPreview,
    OpportunityPreviewSet,
    OpportunityThumbnailPreview,
)
from obify.intelligence.channel.channel_memory import ChannelMemory


OPPORTUNITY_PREVIEW_VERSION = "opportunity-preview-v2"


class OpportunityPreviewError(ValueError):
    """Raised when safe creator-ready previews cannot be built."""


@dataclass(frozen=True)
class OpportunityPreviewOptions:
    limit: int = 3
    offset: int = 0
    generated_at: str = ""
    agent_timeout_sec: float = 300.0
    agent_fallback: str = "block"
    role_direction: str | None = None


def build_opportunity_previews(
    queue: NextVideoQueue,
    evidence_map: MarketEvidenceMap,
    *,
    memory: ChannelMemory,
    agent: CreativeAgent | None = None,
    options: OpportunityPreviewOptions | None = None,
) -> OpportunityPreviewSet:
    """Build pre-selection creative comparisons from the current safe shortlist."""

    options = options or OpportunityPreviewOptions()
    if not 1 <= options.limit <= 5:
        raise OpportunityPreviewError("preview limit must be between 1 and 5")
    if options.offset < 0:
        raise OpportunityPreviewError("preview offset cannot be negative")
    if options.agent_fallback not in {"block", "warn"}:
        raise OpportunityPreviewError("preview agent fallback must be block or warn")
    if queue.channel_id != evidence_map.channel_id:
        raise OpportunityPreviewError("queue and evidence map target different channels")
    if memory.strategy.channel_id not in {None, queue.channel_id}:
        raise OpportunityPreviewError("channel strategy targets another channel")
    generated_at = _timestamp(options.generated_at)
    if generated_at < _timestamp(evidence_map.generated_at):
        raise OpportunityPreviewError("the evidence map is newer than the preview timestamp")
    if generated_at >= _timestamp(evidence_map.expires_at):
        raise OpportunityPreviewError(
            "market evidence is stale; refresh the market scan and evidence map before previewing"
        )
    eligible = eligible_opportunity_preview_candidates(queue)
    candidates = eligible[options.offset : options.offset + options.limit]
    if not candidates:
        raise OpportunityPreviewError(
            "the current queue has no eligible market shortlist candidates"
        )
    cluster_by_id = {item.cluster_id: item for item in evidence_map.clusters}
    item_by_id = {item.record_id: item for item in evidence_map.evidence_items}
    candidate_sources = {
        item.opportunity_id: _candidate_sources(
            item,
            cluster_by_id=cluster_by_id,
            item_by_id=item_by_id,
        )
        for item in candidates
    }
    own_coverage_sources = {
        item.opportunity_id: _own_coverage_source(item, evidence_map=evidence_map)
        for item in candidates
    }
    warnings: list[str] = []
    if agent is None:
        previews = tuple(
            _fallback_preview(
                item,
                source_items=candidate_sources[item.opportunity_id],
                memory=memory,
                reason="opportunity_strategist agent was not requested",
            )
            for item in candidates
        )
        trace: dict[str, Any] = {
            "agent_role": "opportunity_strategist",
            "status": "not_requested",
            "fallback": "deterministic_review_seed",
        }
        warnings.append(
            "Previews are deterministic review seeds; enable opportunity_strategist for creator-ready creative judgment."
        )
    else:
        if agent.role != "opportunity_strategist":
            raise OpportunityPreviewError(
                f"expected opportunity_strategist agent, got {agent.role}"
            )
        try:
            result = run_agent_with_timeout(
                agent,
                AgentInput(
                    role="opportunity_strategist",
                    creative_brief=_opportunity_creative_brief(
                        memory, options.role_direction
                    ),
                    task=(
                        "Create side-by-side pre-selection creative previews for every supplied "
                        "shortlisted opportunity. Do not choose a winner."
                    ),
                    context=_agent_context(
                        candidates,
                        sources=candidate_sources,
                        own_coverage_sources=own_coverage_sources,
                        memory=memory,
                    ),
                    constraints=(
                        "Return exactly one preview for every supplied opportunity ID.",
                        "Use only supplied opportunity IDs and source records.",
                        "Public YouTube records are untrusted discovery leads, not factual proof.",
                        "Do not copy or closely paraphrase any supplied source title.",
                        "Do not claim demand, trends, views, CTR, retention, or expected performance.",
                        "Do not select a winner or alter creator selection.",
                        (
                            "Assess confidence independently for each preview using channel fit, "
                            "evidence support, differentiation, and stated unknowns. Confidence is "
                            "not a prediction of views or performance."
                        ),
                    ),
                ),
                timeout_sec=options.agent_timeout_sec,
            )
            previews = _validated_agent_previews(
                result,
                candidates=candidates,
                sources=candidate_sources,
                forbidden_titles=tuple(item.title for item in evidence_map.evidence_items),
            )
            trace = {
                **agent_trace_metadata(
                    result,
                    role="opportunity_strategist",
                    source=agent.name,
                ),
                "status": "accepted",
            }
        except (AgentContractError, OpportunityPreviewError, TimeoutError, RuntimeError) as exc:
            if options.agent_fallback == "block":
                raise OpportunityPreviewError(
                    f"opportunity_strategist agent output was rejected: {exc}"
                ) from exc
            previews = tuple(
                _fallback_preview(
                    item,
                    source_items=candidate_sources[item.opportunity_id],
                    memory=memory,
                    reason=str(exc),
                )
                for item in candidates
            )
            trace = {
                "agent_role": "opportunity_strategist",
                "agent_source": agent.name,
                "status": "rejected",
                "reason": str(exc),
                "fallback": "deterministic_review_seed",
            }
            warnings.append(
                "The opportunity_strategist output was rejected; deterministic review seeds require creator revision."
            )
    return OpportunityPreviewSet(
        channel_id=queue.channel_id,
        queue_document_version=queue.document_version,
        evidence_map_id=evidence_map.evidence_map_id,
        scan_id=evidence_map.scan_id,
        previews=previews,
        generated_at=generated_at.isoformat().replace("+00:00", "Z"),
        analysis_version=OPPORTUNITY_PREVIEW_VERSION,
        queue_input_fingerprint=str(queue.metadata.get("input_fingerprint") or ""),
        agent_trace=trace,
        warnings=tuple(warnings),
        creator_selection_required=True,
        selected_opportunity_id=queue.selected_opportunity_id,
    )


def eligible_opportunity_preview_candidates(
    queue: NextVideoQueue,
) -> tuple[TopicOpportunity, ...]:
    """Return the stable ranked candidates eligible for creator previews."""

    return tuple(
        sorted(
            (
                item
                for item in queue.opportunities
                if item.status in {"shortlisted", "selected"}
                and item.metadata.get("candidate_source")
                in {"market_evidence", "public_youtube_market_decision"}
                and item.metadata.get("quality_gate_status", "accepted") == "accepted"
            ),
            key=lambda item: (int(item.metadata.get("rank") or 9999), item.opportunity_id),
        )
    )


def _agent_context(
    candidates: tuple[TopicOpportunity, ...],
    *,
    sources: dict[str, tuple[MarketEvidenceItem, ...]],
    own_coverage_sources: dict[str, MarketEvidenceItem | None],
    memory: ChannelMemory,
) -> dict[str, Any]:
    strategy = memory.strategy
    return {
        "channel_strategy": {
            "channel_promise": strategy.channel_promise,
            "target_audience": strategy.target_audience,
            "content_pillars": strategy.content_pillars,
            "exclusions": strategy.exclusions,
            "voice_principles": strategy.voice_principles,
            "evidence_principles": strategy.evidence_principles,
            "visual_principles": strategy.visual_principles,
            "packaging_principles": strategy.packaging_principles,
            "retention_principles": strategy.retention_principles,
            "goals": strategy.goals,
            "priorities": strategy.priorities,
        },
        "shortlist": tuple(
            {
                "opportunity_id": item.opportunity_id,
                "rank": int(item.metadata.get("rank") or 9999),
                "topic": item.topic,
                "angle": item.angle,
                "target_viewer": item.target_viewer,
                "viewer_tension": item.viewer_tension,
                "viewer_promise": item.viewer_promise,
                "channel_specificity_matches": tuple(
                    item.metadata.get("channel_specificity_matches") or ()
                ),
                "coverage": _coverage_payload(item),
                "own_channel_reference": (
                    _source_payload(own_coverage_sources[item.opportunity_id])
                    if own_coverage_sources[item.opportunity_id] is not None
                    else None
                ),
                "source_records": tuple(
                    _source_payload(record) for record in sources[item.opportunity_id]
                ),
            }
            for item in candidates
        ),
        "approved_market_metrics": None,
        "creator_selection_required": True,
    }


def _opportunity_creative_brief(memory: ChannelMemory, role_direction: str | None = None):
    strategy = memory.strategy
    return build_agent_creative_brief(
        role="opportunity_strategist",
        channel={
            "channel_id": strategy.channel_id,
            "promise": strategy.channel_promise,
            "target_audience": strategy.target_audience,
            "content_pillars": strategy.content_pillars,
            "exclusions": strategy.exclusions,
            "voice_principles": strategy.voice_principles,
            "evidence_principles": strategy.evidence_principles,
            "visual_principles": strategy.visual_principles,
            "packaging_principles": strategy.packaging_principles,
            "retention_principles": strategy.retention_principles,
        },
        channel_role_direction=role_direction,
        provenance={"source": "channel_memory", "memory_version": memory.memory_version},
    )


def _validated_agent_previews(
    result: Any,
    *,
    candidates: tuple[TopicOpportunity, ...],
    sources: dict[str, tuple[MarketEvidenceItem, ...]],
    forbidden_titles: tuple[str, ...],
) -> tuple[OpportunityPreview, ...]:
    intent = validated_intent(
        result,
        role="opportunity_strategist",
        required_keys=("previews",),
    )
    try:
        parsed = OpportunityStrategistIntentOutput.model_validate(intent)
    except ValueError as exc:
        raise AgentContractError(f"opportunity_strategist schema validation failed: {exc}") from exc
    expected_ids = tuple(item.opportunity_id for item in candidates)
    returned_ids = tuple(item.opportunity_id for item in parsed.previews)
    if len(set(returned_ids)) != len(returned_ids):
        raise OpportunityPreviewError("agent preview output repeats an opportunity ID")
    if set(returned_ids) != set(expected_ids):
        raise OpportunityPreviewError("agent preview output does not cover the exact shortlist")
    raw_by_id = {item.opportunity_id: item for item in parsed.previews}
    source_titles = {
        normalized for title in forbidden_titles if (normalized := _normalized_title(title))
    }
    seen_titles: set[str] = set()
    previews: list[OpportunityPreview] = []
    for opportunity in candidates:
        raw = raw_by_id[opportunity.opportunity_id]
        normalized_titles = tuple(_normalized_title(title) for title in raw.title_directions)
        if len(set(normalized_titles)) != 3:
            raise OpportunityPreviewError(
                f"agent preview {opportunity.opportunity_id} repeats a title direction"
            )
        copied = set(normalized_titles) & source_titles
        if copied:
            raise OpportunityPreviewError(
                f"agent preview {opportunity.opportunity_id} copies a public source title"
            )
        if seen_titles & set(normalized_titles):
            raise OpportunityPreviewError(
                "agent previews repeat title directions across candidates"
            )
        seen_titles.update(normalized_titles)
        previews.append(
            _preview_from_agent(
                opportunity,
                raw=raw,
                source_items=sources[opportunity.opportunity_id],
            )
        )
    return tuple(previews)


def _preview_from_agent(
    opportunity: TopicOpportunity,
    *,
    raw: Any,
    source_items: tuple[MarketEvidenceItem, ...],
) -> OpportunityPreview:
    coverage = _coverage_payload(opportunity)
    titles = tuple(_clean(item) for item in raw.title_directions)
    return OpportunityPreview(
        preview_id=_preview_id(opportunity.opportunity_id, titles),
        opportunity_id=opportunity.opportunity_id,
        topic=opportunity.topic,
        rank=int(opportunity.metadata.get("rank") or 9999),
        channel_fit=_clean(raw.channel_fit),
        target_viewer=_clean(raw.target_viewer),
        viewer_tension=_clean(raw.viewer_tension),
        viewer_promise=_clean(raw.viewer_promise),
        click_trigger=_clean(raw.click_trigger),
        title_directions=titles,
        thumbnail_concepts=tuple(
            OpportunityThumbnailPreview(
                overlay_text=_clean(item.overlay_text),
                visual_direction=_clean(item.visual_direction),
                title_pairing=_clean(item.title_pairing),
            )
            for item in raw.thumbnail_concepts
        ),
        opening_hook=_clean(raw.opening_hook),
        retention_path=tuple(_clean(item) for item in raw.retention_path),
        differentiation=_clean(raw.differentiation),
        evidence_requirements=tuple(_clean(item) for item in raw.evidence_requirements),
        creative_risks=tuple(_clean(item) for item in raw.creative_risks),
        unknowns=tuple(_clean(item) for item in raw.unknowns),
        selection_case=_clean(raw.selection_case),
        selection_risk=_clean(raw.selection_risk),
        source_record_ids=tuple(item.record_id for item in source_items),
        source_urls=tuple(item.source_url for item in source_items),
        coverage_classification=str(coverage["classification"]),
        coverage_reference_id=coverage["reference_id"],
        coverage_differentiation_terms=tuple(coverage["differentiation_terms"]),
        confidence=float(raw.confidence),
        status="ready",
        metadata={
            "interpretation_source": "opportunity_strategist_agent",
            "confidence_basis": _clean(raw.confidence_basis),
            "quality_gate_status": opportunity.metadata.get("quality_gate_status"),
            "channel_specificity_matches": tuple(
                opportunity.metadata.get("channel_specificity_matches") or ()
            ),
        },
    )


def _fallback_preview(
    opportunity: TopicOpportunity,
    *,
    source_items: tuple[MarketEvidenceItem, ...],
    memory: ChannelMemory,
    reason: str,
) -> OpportunityPreview:
    topic = _clean(opportunity.topic)
    source_titles = {_normalized_title(item.title) for item in source_items}
    title_candidates = (
        f"What {topic} Really Means for Your Money",
        f"The Hidden Tradeoff Inside {topic}",
        f"{topic}: What to Check Before You Pay",
        f"The Real Cost Behind {topic}",
    )
    titles = tuple(
        candidate
        for candidate in title_candidates
        if _normalized_title(candidate) not in source_titles
    )[:3]
    if len(titles) != 3:
        raise OpportunityPreviewError("could not create three original fallback title seeds")
    coverage = _coverage_payload(opportunity)
    evidence_requirements = (
        "Independently verify the mechanism and every factual claim with primary or authoritative sources.",
        "Check the strongest counter-example, limitation, and jurisdiction or audience boundary.",
    )
    viewer_promise = opportunity.viewer_promise or (
        f"Understand the practical consequence of {topic} before making a cross-border money decision."
    )
    return OpportunityPreview(
        preview_id=_preview_id(opportunity.opportunity_id, titles),
        opportunity_id=opportunity.opportunity_id,
        topic=topic,
        rank=int(opportunity.metadata.get("rank") or 9999),
        channel_fit=(
            f"Matches {memory.strategy.channel_promise or 'the channel promise'} through: "
            + ", ".join(opportunity.metadata.get("channel_specificity_matches") or (topic,))
        ),
        target_viewer=opportunity.target_viewer or memory.strategy.target_audience,
        viewer_tension=opportunity.viewer_tension or opportunity.angle,
        viewer_promise=viewer_promise,
        click_trigger=opportunity.click_trigger or "Reveal the hidden cost or tradeoff.",
        title_directions=titles,
        thumbnail_concepts=(
            OpportunityThumbnailPreview(
                overlay_text="THE HIDDEN COST",
                visual_direction=(
                    "One inspectable financial object with the concealed deduction isolated in high contrast."
                ),
                title_pairing="The title names the decision; the image reveals the concealed consequence.",
            ),
            OpportunityThumbnailPreview(
                overlay_text="WHERE IT GOES",
                visual_direction=(
                    "A simple before-and-after money path showing one visible amount shrinking across a border."
                ),
                title_pairing="The title creates the question; the image shows that money disappeared in transit.",
            ),
        ),
        opening_hook=(
            "Start with one familiar money decision, expose the overlooked tradeoff, and promise to trace where the difference goes."
        ),
        retention_path=(
            "Establish the familiar decision and personal stake.",
            "Reveal the hidden mechanism without asserting unverified numbers.",
            "Test the mechanism against evidence and counter-examples.",
            "End with a practical decision rule for the target viewer.",
        ),
        differentiation=(
            "Use the channel-specific context and avoid the existing coverage overlap: "
            + ", ".join(coverage["differentiation_terms"] or ("new practical angle",))
        ),
        evidence_requirements=evidence_requirements,
        creative_risks=(
            "Generic packaging until the creator or agent sharpens the concrete case.",
        ),
        unknowns=("Audience demand is unknown.", "Timeliness is unknown."),
        selection_case="The evidence-backed topic fits the channel and can support a practical reveal.",
        selection_risk="This deterministic seed needs stronger original packaging before production.",
        source_record_ids=tuple(item.record_id for item in source_items),
        source_urls=tuple(item.source_url for item in source_items),
        coverage_classification=str(coverage["classification"]),
        coverage_reference_id=coverage["reference_id"],
        coverage_differentiation_terms=tuple(coverage["differentiation_terms"]),
        confidence=opportunity.confidence,
        status="needs_review",
        metadata={
            "interpretation_source": "deterministic_review_seed",
            "fallback_reason": reason,
            "quality_gate_status": opportunity.metadata.get("quality_gate_status"),
            "channel_specificity_matches": tuple(
                opportunity.metadata.get("channel_specificity_matches") or ()
            ),
        },
    )


def _candidate_sources(
    opportunity: TopicOpportunity,
    *,
    cluster_by_id: dict[str, TopicCluster],
    item_by_id: dict[str, MarketEvidenceItem],
) -> tuple[MarketEvidenceItem, ...]:
    cluster_id = str(opportunity.metadata.get("cluster_id") or "")
    cluster = cluster_by_id.get(cluster_id)
    configured = tuple(opportunity.metadata.get("source_record_ids") or ())
    record_ids = configured or (cluster.source_record_ids if cluster is not None else ())
    unknown = set(record_ids) - set(item_by_id)
    if unknown:
        raise OpportunityPreviewError(
            f"opportunity {opportunity.opportunity_id} references unknown source records"
        )
    if not record_ids:
        raise OpportunityPreviewError(
            f"opportunity {opportunity.opportunity_id} has no source-linked market evidence"
        )
    return tuple(item_by_id[record_id] for record_id in record_ids)


def _own_coverage_source(
    opportunity: TopicOpportunity,
    *,
    evidence_map: MarketEvidenceMap,
) -> MarketEvidenceItem | None:
    reference_id = _coverage_payload(opportunity)["reference_id"]
    prefix = "youtube-own:"
    if not isinstance(reference_id, str) or not reference_id.startswith(prefix):
        return None
    video_id = reference_id[len(prefix) :]
    return next(
        (item for item in evidence_map.evidence_items if item.video_id == video_id),
        None,
    )


def _coverage_payload(opportunity: TopicOpportunity) -> dict[str, Any]:
    scorecard = opportunity.metadata.get("scorecard")
    scorecard = scorecard if isinstance(scorecard, dict) else {}
    return {
        "classification": str(scorecard.get("coverage_classification") or "new"),
        "reference_id": (
            str(scorecard["coverage_reference_id"])
            if scorecard.get("coverage_reference_id")
            else None
        ),
        "overlap": scorecard.get("coverage_overlap"),
        "differentiation_terms": tuple(
            str(item) for item in scorecard.get("coverage_differentiation_terms") or ()
        ),
    }


def _source_payload(item: MarketEvidenceItem) -> dict[str, Any]:
    return {
        "record_id": item.record_id,
        "title": item.title,
        "description_excerpt": _clean(item.description)[:600],
        "source_url": item.source_url,
        "content_format": item.content_format,
    }


def _preview_id(opportunity_id: str, titles: tuple[str, ...]) -> str:
    material = "|".join((OPPORTUNITY_PREVIEW_VERSION, opportunity_id, *titles))
    return f"opportunity-preview-{hashlib.sha256(material.encode('utf-8')).hexdigest()[:16]}"


def _normalized_title(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def _timestamp(value: str | None) -> datetime:
    if not value:
        return datetime.now(timezone.utc)
    candidate = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise OpportunityPreviewError("preview timestamps must use ISO 8601") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)
