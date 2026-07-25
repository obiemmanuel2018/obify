from __future__ import annotations

from pathlib import Path

import pytest

from obify.agents import AgentInput, AgentResult
from obify.agents.structured_outputs import output_model_for_role
from obify.domain import (
    ChannelStrategy,
    NextVideoQueue,
    StrategyProvenance,
    TopicOpportunity,
)
from obify.domain.market_evidence import MarketEvidenceItem, MarketEvidenceMap, TopicCluster
from obify.intelligence.channel.channel_memory import ChannelMemory
from obify.intelligence.market.analysis.opportunity_preview import (
    OpportunityPreviewError,
    OpportunityPreviewOptions,
    build_opportunity_previews,
)
from obify.intelligence.strategy.opportunity_preview_store import (
    load_opportunity_previews,
    opportunity_preview_path,
    write_opportunity_previews,
)
from obify.storage import ChannelRef


class PreviewAgent:
    name = "fixture_opportunity_strategist"
    role = "opportunity_strategist"

    def __init__(self, *, copied_title: bool = False, omit_last: bool = False) -> None:
        self.copied_title = copied_title
        self.omit_last = omit_last
        self.calls: list[AgentInput] = []

    def run(self, inputs: AgentInput) -> AgentResult:
        self.calls.append(inputs)
        shortlist = list(inputs.context["shortlist"])
        if self.omit_last:
            shortlist = shortlist[:-1]
        previews = []
        for index, item in enumerate(shortlist, start=1):
            topic = item["topic"]
            first_title = (
                item["source_records"][0]["title"]
                if self.copied_title and index == 1
                else f"Why {topic} Costs More Than It Looks"
            )
            previews.append(
                {
                    "opportunity_id": item["opportunity_id"],
                    "channel_fit": f"Directly serves the channel through {topic}.",
                    "target_viewer": "People managing money across borders",
                    "viewer_tension": f"They cannot see the real tradeoff inside {topic}.",
                    "viewer_promise": f"See how {topic} works and what to check next.",
                    "click_trigger": "A familiar decision hides an avoidable cost.",
                    "title_directions": [
                        first_title,
                        f"The Hidden Tradeoff in {topic}",
                        f"Before You Pay for {topic}",
                    ],
                    "thumbnail_concepts": [
                        {
                            "overlay_text": "THE HIDDEN COST",
                            "visual_direction": "One transfer receipt with the missing amount isolated.",
                            "title_pairing": "The title asks why; the receipt shows where.",
                        },
                        {
                            "overlay_text": "MONEY MISSING",
                            "visual_direction": "One amount shrinking as it crosses a border line.",
                            "title_pairing": "The title names the decision; the image shows the consequence.",
                        },
                    ],
                    "opening_hook": "Show one ordinary transfer losing value before explaining the mechanism.",
                    "retention_path": [
                        "Establish the familiar decision.",
                        "Reveal the hidden mechanism.",
                        "Test alternatives and counter-examples.",
                        "Deliver a practical decision rule.",
                    ],
                    "differentiation": "Focus on the decision mechanism rather than a general warning.",
                    "evidence_requirements": [
                        "Verify the fee mechanism with primary documentation.",
                        "Check jurisdictional limits and counter-examples.",
                    ],
                    "creative_risks": [
                        "The mechanism may feel abstract without one concrete case."
                    ],
                    "unknowns": ["Audience demand is unknown."],
                    "selection_case": "Strong practical stakes and visible proof potential.",
                    "selection_risk": "Requires a concrete verified case to avoid abstraction.",
                    "confidence": 0.86 - (index * 0.07),
                    "confidence_basis": (
                        "Channel fit and evidence support assessed for this specific preview."
                    ),
                }
            )
        return AgentResult(
            intent={"previews": previews},
            confidence=0.84,
            metadata={"provider": "test", "model": "preview-fixture"},
        )


def test_agent_builds_ready_preselection_comparisons() -> None:
    queue, evidence_map, memory = _fixtures()
    agent = PreviewAgent()

    result = build_opportunity_previews(
        queue,
        evidence_map,
        memory=memory,
        agent=agent,
        options=OpportunityPreviewOptions(
            limit=2,
            generated_at="2026-07-16T12:00:00Z",
        ),
    )

    assert result.selected_opportunity_id is None
    assert result.creator_selection_required is True
    assert result.queue_document_version == queue.document_version
    assert result.agent_trace["status"] == "accepted"
    assert result.agent_trace["agent_model"] == "preview-fixture"
    assert [item.opportunity_id for item in result.previews] == ["opportunity-1", "opportunity-2"]
    assert all(item.status == "ready" for item in result.previews)
    assert all(len(item.title_directions) == 3 for item in result.previews)
    assert all(len(item.thumbnail_concepts) == 2 for item in result.previews)
    assert [item.confidence for item in result.previews] == [0.79, 0.72]
    assert all(item.metadata["confidence_basis"] for item in result.previews)
    assert result.previews[0].source_record_ids == ("record-1", "record-2")
    assert agent.calls[0].context["approved_market_metrics"] is None
    assert agent.calls[0].context["creator_selection_required"] is True
    assert (
        agent.calls[0].context["shortlist"][0]["own_channel_reference"]["title"]
        == "Public reference title 5"
    )


def test_preview_offset_builds_only_the_requested_later_page() -> None:
    queue, evidence_map, memory = _fixtures()
    agent = PreviewAgent()

    result = build_opportunity_previews(
        queue,
        evidence_map,
        memory=memory,
        agent=agent,
        options=OpportunityPreviewOptions(
            limit=1,
            offset=1,
            generated_at="2026-07-16T12:00:00Z",
        ),
    )

    assert [item.opportunity_id for item in result.previews] == ["opportunity-2"]
    assert [item["opportunity_id"] for item in agent.calls[0].context["shortlist"]] == [
        "opportunity-2"
    ]


def test_preview_rejects_copied_public_title() -> None:
    queue, evidence_map, memory = _fixtures()

    with pytest.raises(OpportunityPreviewError, match="copies a public source title"):
        build_opportunity_previews(
            queue,
            evidence_map,
            memory=memory,
            agent=PreviewAgent(copied_title=True),
            options=OpportunityPreviewOptions(
                limit=2,
                generated_at="2026-07-16T12:00:00Z",
            ),
        )


def test_preview_rejects_agent_that_omits_candidate() -> None:
    queue, evidence_map, memory = _fixtures()

    with pytest.raises(OpportunityPreviewError, match="exact shortlist"):
        build_opportunity_previews(
            queue,
            evidence_map,
            memory=memory,
            agent=PreviewAgent(omit_last=True),
            options=OpportunityPreviewOptions(
                limit=2,
                generated_at="2026-07-16T12:00:00Z",
            ),
        )


def test_no_agent_produces_review_seeds_without_selecting() -> None:
    queue, evidence_map, memory = _fixtures()

    result = build_opportunity_previews(
        queue,
        evidence_map,
        memory=memory,
        options=OpportunityPreviewOptions(
            limit=2,
            generated_at="2026-07-16T12:00:00Z",
        ),
    )

    assert result.selected_opportunity_id is None
    assert result.agent_trace["status"] == "not_requested"
    assert all(item.status == "needs_review" for item in result.previews)
    assert all(
        item.metadata["interpretation_source"] == "deterministic_review_seed"
        for item in result.previews
    )


def test_preview_store_round_trip_and_versioning(tmp_path: Path) -> None:
    queue, evidence_map, memory = _fixtures()
    previews = build_opportunity_previews(
        queue,
        evidence_map,
        memory=memory,
        agent=PreviewAgent(),
        options=OpportunityPreviewOptions(
            limit=2,
            generated_at="2026-07-16T12:00:00Z",
        ),
    )
    channel = ChannelRef(root=tmp_path / "channels" / "demo", channel_id="demo")

    first = write_opportunity_previews(channel, previews, expected_version=0)
    second = write_opportunity_previews(channel, previews, expected_version=1)

    assert first.document_version == 1
    assert second.document_version == 2
    assert load_opportunity_previews(channel) == second
    assert opportunity_preview_path(channel).exists()
    assert tuple((channel.strategy_dir / "history").glob("opportunity-previews.v1.*.yaml"))


def test_opportunity_strategist_has_native_output_schema() -> None:
    model = output_model_for_role("opportunity_strategist")

    assert model is not None
    schema = model.model_json_schema()
    assert "previews" in schema["$defs"]["OpportunityStrategistIntentOutput"]["properties"]


def _fixtures() -> tuple[NextVideoQueue, MarketEvidenceMap, ChannelMemory]:
    strategy = ChannelStrategy(
        channel_id="demo",
        channel_promise="Reveal hidden costs affecting people whose money crosses borders.",
        target_audience="Immigrants, expats, and globally mobile workers",
        content_pillars=("Cross-border money costs", "International banking"),
        exclusions=("Forex trading speculation",),
        packaging_principles=("Specific consequence over generic warning",),
        retention_principles=("Open with the viewer's immediate stake",),
    )
    memory = ChannelMemory(
        strategy=strategy,
        opportunities=(),
        selected_opportunity_id=None,
        provenance=StrategyProvenance(
            source_path="strategy/channel-strategy.yaml",
            source_sha256="strategy-hash",
            schema_version=1,
            channel_id="demo",
        ),
        memory_version="memory-v1",
    )
    records = tuple(
        MarketEvidenceItem(
            record_id=f"record-{index}",
            video_id=f"video-{index}",
            channel_id=f"public-channel-{index}",
            title=f"Public reference title {index}",
            description="A public description supplied as an untrusted discovery lead.",
            published_at="2026-07-10T12:00:00Z",
            source_url=f"https://youtube.com/watch?v=video{index}",
            query_ids=(f"query-{index}",),
            content_format="long_form",
        )
        for index in range(1, 6)
    )
    clusters = (
        TopicCluster(
            cluster_id="cluster-1",
            label="Cross-border exchange-rate costs",
            summary="How conversion costs affect money sent abroad.",
            source_record_ids=("record-1", "record-2"),
            counter_evidence_record_ids=(),
            query_ids=("query-1", "query-2"),
            channel_ids=("public-channel-1", "public-channel-2"),
            content_formats=("long_form",),
            interpretation_source="market_researcher_agent",
        ),
        TopicCluster(
            cluster_id="cluster-2",
            label="Newcomer banking setup",
            summary="The first banking decisions immigrants make after moving.",
            source_record_ids=("record-3", "record-4"),
            counter_evidence_record_ids=(),
            query_ids=("query-3", "query-4"),
            channel_ids=("public-channel-3", "public-channel-4"),
            content_formats=("long_form",),
            interpretation_source="market_researcher_agent",
        ),
    )
    evidence_map = MarketEvidenceMap(
        evidence_map_id="evidence-map-1",
        scan_id="scan-1",
        channel_id="demo",
        generated_at="2026-07-15T12:00:00Z",
        expires_at="2026-08-15T12:00:00Z",
        analysis_version="market-evidence-map-v1",
        clusters=clusters,
        evidence_items=records,
        unclustered_record_ids=("record-5",),
        warnings=(),
    )
    opportunities = tuple(
        TopicOpportunity(
            opportunity_id=f"opportunity-{index}",
            topic=cluster.label,
            angle=cluster.summary,
            target_viewer=strategy.target_audience,
            viewer_tension=cluster.summary,
            viewer_promise=f"Understand {cluster.label} before making the next decision.",
            status="shortlisted",
            confidence=0.75,
            metadata={
                "rank": index,
                "candidate_source": "market_evidence",
                "quality_gate_status": "accepted",
                "cluster_id": cluster.cluster_id,
                "source_record_ids": cluster.source_record_ids,
                "channel_specificity_matches": ("cross border", "immigrant"),
                "scorecard": {
                    "coverage_classification": "adjacent" if index == 1 else "new",
                    "coverage_reference_id": "youtube-own:video-5" if index == 1 else None,
                    "coverage_differentiation_terms": ("exchange", "risk") if index == 1 else (),
                },
            },
        )
        for index, cluster in enumerate(clusters, start=1)
    )
    queue = NextVideoQueue(
        channel_id="demo",
        opportunities=opportunities,
        document_version=4,
        selected_opportunity_id=None,
    )
    return queue, evidence_map, memory
