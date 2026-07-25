from __future__ import annotations

from dataclasses import asdict, replace
from typing import Any, Iterable

from obify.domain.channel_strategy import TopicOpportunity
from obify.domain.opportunity_preview import OpportunityPreview, OpportunityPreviewSet
from obify.domain.recommendations import NextVideoQueue
from obify.intelligence.strategy.opportunity_preview_store import (
    load_opportunity_previews,
    opportunity_preview_path,
)
from obify.intelligence.strategy.recommendation_queue import (
    load_next_video_queue,
    next_video_queue_path,
    write_next_video_queue,
)
from obify.storage import ChannelRef


MARKET_CANDIDATE_SOURCES = {"market_evidence", "public_youtube_market_decision"}


class PreviewSelectionError(ValueError):
    """Raised when a market opportunity cannot safely cross into planning."""


def is_market_preview_candidate(opportunity: TopicOpportunity) -> bool:
    return str(opportunity.metadata.get("candidate_source") or "") in MARKET_CANDIDATE_SOURCES


def select_previewed_opportunity(
    channel: ChannelRef,
    opportunity_id: str,
    *,
    current_evidence_map_id: str,
    expected_queue_version: int | None = None,
) -> NextVideoQueue:
    """Select a market candidate only from a current, creator-visible preview."""

    queue = load_next_video_queue(channel)
    if queue is None:
        raise PreviewSelectionError(
            f"No next-video queue exists at {next_video_queue_path(channel)}."
        )
    previews = load_opportunity_previews(channel)
    if previews is None:
        raise PreviewSelectionError(
            f"No opportunity preview exists at {opportunity_preview_path(channel)}. "
            f"Run 'obify strategy preview {channel.channel_id}' before selecting a market opportunity."
        )
    _validate_preview_set(
        channel,
        queue,
        previews,
        current_evidence_map_id=current_evidence_map_id,
    )
    target = next(
        (item for item in queue.opportunities if item.opportunity_id == opportunity_id),
        None,
    )
    if target is None:
        raise PreviewSelectionError(f"Unknown opportunity {opportunity_id!r}.")
    if target.status in {"rejected", "produced"}:
        raise PreviewSelectionError(
            f"Opportunity {opportunity_id!r} has status {target.status!r} and cannot be selected."
        )
    if not is_market_preview_candidate(target):
        raise PreviewSelectionError(
            f"Opportunity {opportunity_id!r} is not a market-preview candidate."
        )
    if str(target.metadata.get("quality_gate_status") or "accepted") != "accepted":
        raise PreviewSelectionError(
            f"Opportunity {opportunity_id!r} did not pass the market quality gate."
        )
    preview = next(
        (item for item in previews.previews if item.opportunity_id == opportunity_id),
        None,
    )
    if preview is None:
        raise PreviewSelectionError(
            f"Opportunity {opportunity_id!r} is not included in the current preview set."
        )
    if preview.status != "ready":
        raise PreviewSelectionError(
            f"Opportunity {opportunity_id!r} needs review before it can be selected."
        )

    enriched = _apply_preview(target, preview, previews)
    opportunities = tuple(
        enriched
        if item.opportunity_id == opportunity_id
        else replace(item, status="shortlisted")
        if item.status == "selected"
        else item
        for item in queue.opportunities
    )
    updated = replace(
        queue,
        selected_opportunity_id=opportunity_id,
        opportunities=opportunities,
        metadata={
            **queue.metadata,
            "selection_policy": "explicit",
            "preview_handoff_applied": True,
            "selected_preview_id": preview.preview_id,
            "selected_preview_set_version": previews.document_version,
            "selected_preview_evidence_map_id": previews.evidence_map_id,
        },
    )
    return write_next_video_queue(
        channel,
        updated,
        expected_version=(
            queue.document_version if expected_queue_version is None else expected_queue_version
        ),
    )


def _validate_preview_set(
    channel: ChannelRef,
    queue: NextVideoQueue,
    previews: OpportunityPreviewSet,
    *,
    current_evidence_map_id: str,
) -> None:
    if previews.channel_id != channel.channel_id or queue.channel_id != channel.channel_id:
        raise PreviewSelectionError("Preview, queue, and target channel must match.")
    queue_fingerprint = str(queue.metadata.get("input_fingerprint") or "")
    if previews.queue_input_fingerprint and queue_fingerprint:
        if previews.queue_input_fingerprint != queue_fingerprint:
            raise PreviewSelectionError(
                "The opportunity preview is stale because the recommendations changed. "
                f"Run 'obify strategy preview {channel.channel_id}' again."
            )
    elif previews.queue_document_version != queue.document_version:
        raise PreviewSelectionError(
            "The opportunity preview is stale because the next-video queue changed. "
            f"Run 'obify strategy preview {channel.channel_id}' again."
        )
    if previews.evidence_map_id != current_evidence_map_id:
        raise PreviewSelectionError(
            "The opportunity preview is stale because the market evidence map changed. "
            f"Run 'obify strategy preview {channel.channel_id}' again."
        )


def _apply_preview(
    opportunity: TopicOpportunity,
    preview: OpportunityPreview,
    previews: OpportunityPreviewSet,
) -> TopicOpportunity:
    thumbnails = tuple(asdict(item) for item in preview.thumbnail_concepts)
    constraints = _unique(
        (
            *opportunity.constraints,
            "Treat public YouTube references as discovery leads, not factual evidence.",
            "Independently verify every factual claim before scripting.",
            "Do not copy source titles, descriptions, scripts, thumbnail layouts, or branding.",
            "Do not infer audience demand or performance from public video records alone.",
        )
    )
    contract: dict[str, Any] = {
        "preview_id": preview.preview_id,
        "opportunity_id": preview.opportunity_id,
        "preview_set_document_version": previews.document_version,
        "queue_source_document_version": previews.queue_document_version,
        "evidence_map_id": previews.evidence_map_id,
        "scan_id": previews.scan_id,
        "generated_at": previews.generated_at,
        "status": preview.status,
        "channel_fit": preview.channel_fit,
        "differentiation": preview.differentiation,
        "selection_case": preview.selection_case,
        "selection_risk": preview.selection_risk,
        "confidence": preview.confidence,
        "confidence_basis": preview.metadata.get("confidence_basis"),
        "source_record_ids": preview.source_record_ids,
        "source_urls": preview.source_urls,
        "thumbnail_concepts": thumbnails,
        "evidence_requirements": preview.evidence_requirements,
        "unknowns": preview.unknowns,
        "coverage_classification": preview.coverage_classification,
        "coverage_reference_id": preview.coverage_reference_id,
        "coverage_differentiation_terms": preview.coverage_differentiation_terms,
        "creator_selection_required": True,
        "provenance": "creative_judgment",
        "no_copying_required": True,
        "preview_handoff_applied": True,
    }
    return replace(
        opportunity,
        target_viewer=preview.target_viewer,
        viewer_tension=preview.viewer_tension,
        viewer_promise=preview.viewer_promise,
        click_trigger=preview.click_trigger,
        title_directions=preview.title_directions,
        thumbnail_concept=preview.thumbnail_concepts[0].visual_direction,
        title_thumbnail_relationship=preview.thumbnail_concepts[0].title_pairing,
        opening_contract=preview.opening_hook,
        retention_spine=preview.retention_path,
        must_cover_evidence=preview.evidence_requirements,
        visual_proof_opportunities=tuple(
            item.visual_direction for item in preview.thumbnail_concepts
        ),
        risks=_unique((*opportunity.risks, *preview.creative_risks, preview.selection_risk)),
        constraints=constraints,
        evidence_ids=_unique((*opportunity.evidence_ids, *preview.source_record_ids)),
        confidence=preview.confidence,
        status="selected",
        metadata={
            **opportunity.metadata,
            "preview_handoff_applied": True,
            "selected_preview_id": preview.preview_id,
            "opportunity_preview_contract": contract,
        },
    )


def _unique(values: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(value.strip() for value in values if value and value.strip()))
