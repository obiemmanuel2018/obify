from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from obify.domain import ProductionBrief
from obify.domain.channel_strategy import ChannelStrategy, StrategyProvenance, TopicOpportunity
from obify.domain.opportunity_preview import (
    OpportunityPreview,
    OpportunityPreviewSet,
    OpportunityThumbnailPreview,
)
from obify.domain.recommendations import NextVideoQueue
from obify.intelligence.channel.channel_memory import ChannelMemory
from obify.intelligence.strategy.opportunity_preview_store import (
    load_opportunity_previews,
    write_opportunity_previews,
)
from obify.intelligence.strategy.preview_selection import (
    PreviewSelectionError,
    select_previewed_opportunity,
)
from obify.intelligence.strategy.recommendation_queue import (
    load_next_video_queue,
    write_next_video_queue,
)
from obify.intelligence.strategy.strategy_builder import build_episode_strategy_brief
from obify.pipeline.stages.plan.strategy.handoff import (
    apply_strategy_to_production_brief,
    episode_strategy_payload,
    strategy_alignment_contract,
)
from obify.storage import ChannelRef


def test_preview_selection_enriches_queue_and_planning_contract(tmp_path: Path) -> None:
    channel, queue, previews = _write_fixtures(tmp_path)

    selected_queue = select_previewed_opportunity(
        channel,
        "market-1",
        current_evidence_map_id="evidence-map-1",
    )

    assert selected_queue.document_version == 2
    assert selected_queue.selected_opportunity_id == "market-1"
    selected = next(item for item in selected_queue.opportunities if item.status == "selected")
    assert selected.viewer_promise == "See exactly where the hidden conversion loss occurs."
    assert selected.title_directions == previews.previews[0].title_directions
    assert selected.opening_contract == previews.previews[0].opening_hook
    assert selected.must_cover_evidence == previews.previews[0].evidence_requirements
    assert selected.evidence_ids == ("existing-evidence", "record-1", "record-2")
    assert "Do not copy source titles" in " ".join(selected.constraints)
    contract = selected.metadata["opportunity_preview_contract"]
    assert contract["preview_id"] == "preview-market-1"
    assert contract["source_record_ids"] == ("record-1", "record-2")
    assert contract["no_copying_required"] is True
    assert len(contract["thumbnail_concepts"]) == 2
    assert selected_queue.metadata["preview_handoff_applied"] is True

    # Selection changes the queue, not the creator-visible record they selected from.
    assert load_opportunity_previews(channel) == previews
    assert load_opportunity_previews(channel).selected_opportunity_id is None
    persisted_queue = load_next_video_queue(channel)
    assert persisted_queue is not None
    assert persisted_queue.document_version == selected_queue.document_version
    assert persisted_queue.selected_opportunity_id == selected_queue.selected_opportunity_id
    persisted_selected = next(
        item for item in persisted_queue.opportunities if item.status == "selected"
    )
    persisted_contract = persisted_selected.metadata["opportunity_preview_contract"]

    memory = ChannelMemory(
        strategy=ChannelStrategy(
            channel_id="demo",
            channel_promise="Reveal hidden cross-border money costs.",
            target_audience="People whose money crosses borders",
        ),
        opportunities=(persisted_selected,),
        selected_opportunity_id=persisted_selected.opportunity_id,
        provenance=StrategyProvenance(
            source_path="strategy/channel-strategy.yaml",
            source_sha256="strategy-hash",
            schema_version=1,
            channel_id="demo",
        ),
        memory_version="memory-v1",
        recommendation_queue=persisted_queue,
    )
    brief = build_episode_strategy_brief(memory, persisted_selected)
    assert brief.metadata["opportunity_preview_contract"]["preview_id"] == "preview-market-1"
    assert episode_strategy_payload(brief)["opportunity_preview_contract"] == persisted_contract
    assert strategy_alignment_contract(brief)["opportunity_preview_contract"] == persisted_contract

    production = apply_strategy_to_production_brief(
        ProductionBrief(title="Draft", premise="Draft premise"),
        brief,
    )
    assert production.metadata["opportunity_preview_contract"] == persisted_contract
    assert production.metadata["creative_brief"]["preview_id"] == "preview-market-1"
    assert production.hook == previews.previews[0].opening_hook


def test_preview_selection_rejects_stale_queue(tmp_path: Path) -> None:
    channel, queue, _ = _write_fixtures(tmp_path)
    write_next_video_queue(
        channel,
        replace(
            queue,
            metadata={**queue.metadata, "input_fingerprint": "changed-fingerprint"},
        ),
        expected_version=1,
    )

    with pytest.raises(PreviewSelectionError, match="recommendations changed"):
        select_previewed_opportunity(
            channel,
            "market-1",
            current_evidence_map_id="evidence-map-1",
        )


def test_preview_selection_can_repeat_without_invalidating_same_recommendations(
    tmp_path: Path,
) -> None:
    channel, _, _ = _write_fixtures(tmp_path)

    first = select_previewed_opportunity(
        channel,
        "market-1",
        current_evidence_map_id="evidence-map-1",
    )
    second = select_previewed_opportunity(
        channel,
        "market-1",
        current_evidence_map_id="evidence-map-1",
    )

    assert second.document_version == first.document_version + 1
    assert second.selected_opportunity_id == "market-1"


def test_preview_selection_rejects_changed_evidence_map(tmp_path: Path) -> None:
    channel, _, _ = _write_fixtures(tmp_path)

    with pytest.raises(PreviewSelectionError, match="evidence map changed"):
        select_previewed_opportunity(
            channel,
            "market-1",
            current_evidence_map_id="evidence-map-2",
        )


def test_preview_selection_rejects_preview_needing_review(tmp_path: Path) -> None:
    channel, _, previews = _write_fixtures(tmp_path)
    write_opportunity_previews(
        channel,
        replace(previews, previews=(replace(previews.previews[0], status="needs_review"),)),
        expected_version=1,
    )
    current_queue = load_next_video_queue(channel)
    current_previews = load_opportunity_previews(channel)
    write_next_video_queue(channel, current_queue, expected_version=1)
    write_opportunity_previews(
        channel,
        replace(current_previews, queue_document_version=2),
        expected_version=2,
    )

    with pytest.raises(PreviewSelectionError, match="needs review"):
        select_previewed_opportunity(
            channel,
            "market-1",
            current_evidence_map_id="evidence-map-1",
        )


def _write_fixtures(
    tmp_path: Path,
) -> tuple[ChannelRef, NextVideoQueue, OpportunityPreviewSet]:
    channel = ChannelRef(root=tmp_path / "channels" / "demo", channel_id="demo")
    opportunity = TopicOpportunity(
        opportunity_id="market-1",
        topic="The hidden exchange-rate loss",
        rationale="A specific financial consequence aligned with the channel.",
        evidence_ids=("existing-evidence",),
        status="shortlisted",
        metadata={
            "candidate_source": "market_evidence",
            "quality_gate_status": "accepted",
            "input_fingerprint": "candidate-fingerprint",
        },
    )
    queue = write_next_video_queue(
        channel,
        NextVideoQueue(
            channel_id="demo",
            opportunities=(opportunity,),
            source_memory_version="memory-v1",
            generated_at="2026-07-16T10:00:00Z",
            metadata={"input_fingerprint": "recommendation-fingerprint"},
        ),
        expected_version=0,
    )
    preview = OpportunityPreview(
        preview_id="preview-market-1",
        opportunity_id="market-1",
        topic=opportunity.topic,
        rank=1,
        channel_fit="Directly exposes a hidden cross-border money cost.",
        target_viewer="A worker sending money across borders",
        viewer_tension="They cannot tell how much value disappears during conversion.",
        viewer_promise="See exactly where the hidden conversion loss occurs.",
        click_trigger="The gap between the quoted rate and money received",
        title_directions=(
            "The Exchange Rate You See Is Not What You Get",
            "Where Your Money Disappears During Conversion",
            "The Hidden Cost Inside Every Currency Transfer",
        ),
        thumbnail_concepts=(
            OpportunityThumbnailPreview(
                overlay_text="MONEY MISSING",
                visual_direction="A transfer receipt with the received amount circled",
                title_pairing="The Exchange Rate You See Is Not What You Get",
            ),
            OpportunityThumbnailPreview(
                overlay_text="THE REAL RATE",
                visual_direction="Quoted and effective rates shown side by side",
                title_pairing="Where Your Money Disappears During Conversion",
            ),
        ),
        opening_hook="Show two equal transfers that deliver different final amounts.",
        retention_path=(
            "Reveal the visible quote",
            "Trace the conversion chain",
            "Calculate the effective rate",
            "Give the viewer a repeatable check",
        ),
        differentiation="Follow one realistic transfer from quote to receipt.",
        evidence_requirements=(
            "Primary documentation for the fee and rate mechanics",
            "A reproducible worked conversion example",
        ),
        creative_risks=("Do not imply every provider applies the same spread.",),
        unknowns=("The exact provider used in the worked example",),
        selection_case="Practical, channel-native, and visually demonstrable.",
        selection_risk="The example can date quickly when rates change.",
        source_record_ids=("record-1", "record-2"),
        source_urls=("https://youtube.com/watch?v=one", "https://youtube.com/watch?v=two"),
        coverage_classification="adjacent",
        coverage_reference_id="episode-2",
        coverage_differentiation_terms=("effective rate", "receipt"),
        confidence=0.82,
    )
    previews = write_opportunity_previews(
        channel,
        OpportunityPreviewSet(
            channel_id="demo",
            queue_document_version=queue.document_version,
            evidence_map_id="evidence-map-1",
            scan_id="scan-1",
            previews=(preview,),
            generated_at="2026-07-16T10:05:00Z",
            analysis_version="opportunity-preview-v1",
            queue_input_fingerprint="recommendation-fingerprint",
        ),
        expected_version=0,
    )
    return channel, queue, previews
