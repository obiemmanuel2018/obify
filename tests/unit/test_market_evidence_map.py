from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from obify.intelligence.market.analysis import topic_clustering

from obify.agents import AgentInput, AgentResult
from obify.agents.structured_outputs import (
    MarketResearcherAgentOutput,
    output_model_for_role,
)
from obify.domain.market_catalog import MarketEvidenceCatalog
from obify.domain.market_intelligence import (
    MarketAnalysisAccess,
    MarketProfile,
    PublicEvidenceLifecycle,
    PublicVideoRecord,
)
from obify.intelligence.market.analysis.channel_grounding import (
    build_own_channel_grounding,
)
from obify.intelligence.market.analysis.discovery_adapter import (
    evidence_map_to_discovery_result,
    market_discovery_path,
    write_market_discovery_result,
)
from obify.intelligence.market.analysis.evidence_store import (
    MarketEvidenceBatchCache,
    load_market_evidence_map,
    write_market_evidence_map,
)
from obify.intelligence.market.collection.query_plan import build_market_research_plan
from obify.intelligence.market.analysis.topic_clustering import (
    TopicClusteringError,
    TopicClusteringOptions,
    build_market_evidence_map,
)
from obify.storage import ChannelRef


class FakeMarketResearcher:
    name = "fake_market_researcher"
    role = "market_researcher"

    def __init__(self, intent: dict[str, Any]) -> None:
        self.intent = intent
        self.inputs: list[AgentInput] = []

    def run(self, inputs: AgentInput) -> AgentResult:
        self.inputs.append(inputs)
        return AgentResult(
            intent=self.intent,
            confidence=0.8,
            metadata={"provider": "fake", "model": "market-test"},
        )


class BatchingMarketResearcher:
    name = "batching_market_researcher"
    role = "market_researcher"

    def __init__(self) -> None:
        self.inputs: list[AgentInput] = []

    def run(self, inputs: AgentInput) -> AgentResult:
        self.inputs.append(inputs)
        record_ids = [record["record_id"] for record in inputs.context["records"]]
        return AgentResult(
            intent={
                "clusters": [
                    {
                        "label": f"Batch {len(self.inputs)}",
                        "summary": "A validated batch of public records.",
                        "source_record_ids": record_ids,
                    }
                ],
            },
            confidence=0.85,
            metadata={"provider": "fake", "model": "market-batch-test"},
        )


class PartiallyFailingMarketResearcher(BatchingMarketResearcher):
    name = "partially_failing_market_researcher"

    def run(self, inputs: AgentInput) -> AgentResult:
        if self.inputs:
            raise RuntimeError("simulated provider timeout")
        return super().run(inputs)


def test_deterministic_evidence_map_preserves_sources_formats_and_full_membership() -> None:
    profile, plan, catalog = _fixtures()

    evidence_map = build_market_evidence_map(
        catalog,
        profile=profile,
        research_plan=plan,
        options=TopicClusteringOptions(generated_at="2026-07-15T13:00:00Z"),
    )

    assert len(evidence_map.clusters) == 2
    grouped = next(
        cluster for cluster in evidence_map.clusters if len(cluster.source_record_ids) == 2
    )
    assert set(grouped.source_record_ids) == {
        "youtube-video-video-1",
        "youtube-video-video-2",
    }
    item_by_id = {item.record_id: item for item in evidence_map.evidence_items}
    assert item_by_id["youtube-video-video-1"].content_format == "long_form"
    assert item_by_id["youtube-video-video-2"].content_format == "short_duration_candidate"
    assert item_by_id["youtube-video-video-3"].content_format == "live"
    assigned = {
        record_id for cluster in evidence_map.clusters for record_id in cluster.source_record_ids
    }
    assert assigned | set(evidence_map.unclustered_record_ids) == set(item_by_id)
    assert evidence_map.contains_derived_market_metrics is False


def test_own_uploads_ground_channel_coverage_without_supporting_market_clusters() -> None:
    profile, plan, catalog = _fixtures()
    own_channel_id = "channel-video-1"
    catalog = replace(
        catalog,
        own_channel_id=own_channel_id,
        tracked_channel_video_ids={own_channel_id: ("video-1",)},
    )

    evidence_map = build_market_evidence_map(
        catalog,
        profile=profile,
        research_plan=plan,
        options=TopicClusteringOptions(generated_at="2026-07-15T13:00:00Z"),
    )
    grounding = build_own_channel_grounding(catalog)

    clustered = {
        record_id for cluster in evidence_map.clusters for record_id in cluster.source_record_ids
    }
    assert "youtube-video-video-1" not in clustered
    assert "youtube-video-video-1" in evidence_map.unclustered_record_ids
    assert any("own-channel upload" in warning for warning in evidence_map.warnings)
    assert grounding.grounded is True
    assert grounding.video_ids == ("video-1",)
    assert grounding.references[0].reference_id == "youtube-own:video-1"
    assert grounding.references[0].source == "own_channel_upload"
    assert "fees quietly drain your paycheck" in grounding.references[0].coverage_text


def test_market_researcher_output_is_accepted_only_with_exact_source_language() -> None:
    profile, plan, catalog = _fixtures()
    agent = FakeMarketResearcher(
        {
            "clusters": [
                {
                    "label": "The hidden-fee trap",
                    "summary": "Records describing recurring charges people overlook.",
                    "source_record_ids": [
                        "youtube-video-video-1",
                        "youtube-video-video-2",
                    ],
                    "counter_evidence_record_ids": ["youtube-video-video-3"],
                    "audience_phrases": ["fees quietly drain your paycheck"],
                }
            ],
        }
    )

    evidence_map = build_market_evidence_map(
        catalog,
        profile=profile,
        research_plan=plan,
        agent=agent,
        options=TopicClusteringOptions(generated_at="2026-07-15T13:00:00Z"),
    )

    assert evidence_map.clusters[0].interpretation_source == "market_researcher_agent"
    assert evidence_map.clusters[0].audience_phrases == ("fees quietly drain your paycheck",)
    assert evidence_map.agent_trace["status"] == "accepted"
    assert agent.inputs[0].role == "market_researcher"
    assert any("Do not calculate scores" in value for value in agent.inputs[0].constraints)


def test_market_researcher_sanitizes_safe_contract_defects() -> None:
    profile, plan, catalog = _fixtures()
    agent = FakeMarketResearcher(
        {
            "clusters": [
                {
                    "label": "The hidden-fee trap",
                    "summary": "Records describing recurring charges people overlook.",
                    "source_record_ids": [
                        "youtube-video-video-1",
                        "youtube-video-video-1",
                    ],
                    "counter_evidence_record_ids": [
                        "youtube-video-video-1",
                        "youtube-video-video-3",
                        "youtube-video-video-3",
                    ],
                    "audience_phrases": [
                        "everyone wants this",
                        "fees quietly drain your paycheck",
                    ],
                }
            ],
        }
    )

    evidence_map = build_market_evidence_map(
        catalog,
        profile=profile,
        research_plan=plan,
        agent=agent,
        options=TopicClusteringOptions(generated_at="2026-07-15T13:00:00Z"),
    )

    cluster = evidence_map.clusters[0]
    assert cluster.source_record_ids == ("youtube-video-video-1",)
    assert cluster.counter_evidence_record_ids == ("youtube-video-video-3",)
    assert cluster.audience_phrases == ("fees quietly drain your paycheck",)
    assert evidence_map.unclustered_record_ids == (
        "youtube-video-video-2",
        "youtube-video-video-3",
    )
    assert evidence_map.agent_trace["status"] == "accepted"
    assert evidence_map.agent_trace["agent_attempts"] == 1
    assert set(evidence_map.agent_trace["contract_repairs"]) == {
        "cluster_1:duplicate_source_ids_removed",
        "cluster_1:duplicate_counter_ids_removed",
        "cluster_1:support_counter_overlap_removed",
        "cluster_1:invalid_audience_phrase_removed",
    }
    assert len(agent.inputs) == 1


def test_market_researcher_batches_large_catalogs(monkeypatch: pytest.MonkeyPatch) -> None:
    profile, plan, catalog = _fixtures()
    agent = BatchingMarketResearcher()
    monkeypatch.setattr(topic_clustering, "DEFAULT_AGENT_BATCH_SIZE", 2)
    progress: list[tuple[int, int]] = []

    evidence_map = build_market_evidence_map(
        catalog,
        profile=profile,
        research_plan=plan,
        agent=agent,
        options=TopicClusteringOptions(
            generated_at="2026-07-15T13:00:00Z",
            batch_progress=lambda current, total: progress.append((current, total)),
        ),
    )

    assigned = {
        record_id for cluster in evidence_map.clusters for record_id in cluster.source_record_ids
    }
    assert len(agent.inputs) == 3
    assert assigned == {item.record_id for item in evidence_map.evidence_items}
    assert evidence_map.agent_trace["status"] == "accepted"
    assert evidence_map.agent_trace["agent_batches"] == 2
    assert evidence_map.agent_trace["agent_attempts"] == 2
    assert evidence_map.agent_trace["agent_model"] == "market-batch-test"

    assert progress == [(1, 2), (2, 2)]


def test_warn_fallback_is_scoped_to_one_failed_batch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile, plan, catalog = _fixtures()
    agent = PartiallyFailingMarketResearcher()
    monkeypatch.setattr(topic_clustering, "DEFAULT_AGENT_BATCH_SIZE", 2)

    evidence_map = build_market_evidence_map(
        catalog,
        profile=profile,
        research_plan=plan,
        agent=agent,
        options=TopicClusteringOptions(
            generated_at="2026-07-15T13:00:00Z",
            agent_fallback="warn",
        ),
    )

    assert evidence_map.agent_trace["status"] == "partial"
    assert evidence_map.agent_trace["accepted_batches"] == 1
    assert evidence_map.agent_trace["rejected_batches"] == 1
    assert {cluster.interpretation_source for cluster in evidence_map.clusters} == {
        "market_researcher_agent",
        "deterministic",
    }
    assert any("deterministic clustering used" in warning for warning in evidence_map.warnings)


def test_partial_agent_map_retry_reuses_accepted_clusters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile, plan, catalog = _fixtures()
    monkeypatch.setattr(topic_clustering, "DEFAULT_AGENT_BATCH_SIZE", 2)
    partial = build_market_evidence_map(
        catalog,
        profile=profile,
        research_plan=plan,
        agent=PartiallyFailingMarketResearcher(),
        options=TopicClusteringOptions(
            generated_at="2026-07-15T13:00:00Z",
            agent_fallback="warn",
        ),
    )
    retry_agent = BatchingMarketResearcher()

    completed = build_market_evidence_map(
        catalog,
        profile=profile,
        research_plan=plan,
        agent=retry_agent,
        base_evidence_map=partial,
        options=TopicClusteringOptions(
            generated_at="2026-07-15T13:05:00Z",
            agent_fallback="warn",
        ),
    )

    assert len(retry_agent.inputs) == 1
    assert len(retry_agent.inputs[0].context["records"]) == 1
    assert completed.agent_trace["status"] == "accepted"
    assert completed.agent_trace["preserved_agent_records"] == 2
    assert all(
        cluster.interpretation_source == "market_researcher_agent" for cluster in completed.clusters
    )


def test_batch_checkpoints_resume_without_a_completed_evidence_map(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile, plan, catalog = _fixtures()
    monkeypatch.setattr(topic_clustering, "DEFAULT_AGENT_BATCH_SIZE", 2)
    channel = ChannelRef(root=tmp_path / "channels" / "demo", channel_id="demo")
    cache = MarketEvidenceBatchCache(channel, catalog.scan_id)
    agent = PartiallyFailingMarketResearcher()

    partial = build_market_evidence_map(
        catalog,
        profile=profile,
        research_plan=plan,
        agent=agent,
        options=TopicClusteringOptions(
            generated_at="2026-07-15T13:00:00Z",
            agent_fallback="warn",
            batch_cache=cache,
        ),
    )

    checkpoint_dir = (
        channel.root
        / "cache"
        / "intelligence"
        / "public-youtube"
        / "scans"
        / catalog.scan_id
        / "analysis-batches"
    )
    assert len(tuple(checkpoint_dir.glob("*.json"))) == 1
    assert partial.agent_trace["status"] == "partial"

    agent.inputs.clear()
    reused: list[tuple[int, int]] = []
    completed = build_market_evidence_map(
        catalog,
        profile=profile,
        research_plan=plan,
        agent=agent,
        options=TopicClusteringOptions(
            generated_at="2026-07-15T13:05:00Z",
            agent_fallback="warn",
            batch_cache=cache,
            batch_reuse_progress=lambda current, total: reused.append((current, total)),
        ),
    )

    assert len(agent.inputs) == 1
    assert len(agent.inputs[0].context["records"]) == 1
    assert reused == [(1, 2)]
    assert completed.agent_trace["reused_batches"] == 1
    assert completed.agent_trace["executed_batches"] == 1
    assert completed.agent_trace["status"] == "accepted"
    assert all(
        cluster.interpretation_source == "market_researcher_agent" for cluster in completed.clusters
    )
    assert len(tuple(checkpoint_dir.glob("*.json"))) == 2


def test_batch_checkpoint_invalidates_when_agent_model_changes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile, plan, catalog = _fixtures()
    monkeypatch.setattr(topic_clustering, "DEFAULT_AGENT_BATCH_SIZE", 2)
    channel = ChannelRef(root=tmp_path / "channels" / "demo", channel_id="demo")
    cache = MarketEvidenceBatchCache(channel, catalog.scan_id)
    first_agent = BatchingMarketResearcher()
    first_agent.model = "market-model-a"
    build_market_evidence_map(
        catalog,
        profile=profile,
        research_plan=plan,
        agent=first_agent,
        options=TopicClusteringOptions(
            generated_at="2026-07-15T13:00:00Z",
            batch_cache=cache,
        ),
    )

    second_agent = BatchingMarketResearcher()
    second_agent.model = "market-model-b"
    reused: list[tuple[int, int]] = []
    result = build_market_evidence_map(
        catalog,
        profile=profile,
        research_plan=plan,
        agent=second_agent,
        options=TopicClusteringOptions(
            generated_at="2026-07-15T13:05:00Z",
            batch_cache=cache,
            batch_reuse_progress=lambda current, total: reused.append((current, total)),
        ),
    )

    assert len(second_agent.inputs) == 3
    assert reused == []
    assert result.agent_trace["reused_batches"] == 0
    assert result.agent_trace["executed_batches"] == 2


def test_market_researcher_unclusters_cross_cluster_duplicates() -> None:
    profile, plan, catalog = _fixtures()
    agent = FakeMarketResearcher(
        {
            "clusters": [
                {
                    "label": "One",
                    "summary": "First assignment.",
                    "source_record_ids": [
                        "youtube-video-video-1",
                        "youtube-video-video-2",
                    ],
                },
                {
                    "label": "Two",
                    "summary": "Competing assignment.",
                    "source_record_ids": [
                        "youtube-video-video-1",
                        "youtube-video-video-3",
                    ],
                },
            ],
        }
    )

    evidence_map = build_market_evidence_map(
        catalog,
        profile=profile,
        research_plan=plan,
        agent=agent,
        options=TopicClusteringOptions(generated_at="2026-07-15T13:00:00Z"),
    )

    assert {cluster.source_record_ids for cluster in evidence_map.clusters} == {
        ("youtube-video-video-2",),
        ("youtube-video-video-3",),
    }
    assert evidence_map.unclustered_record_ids == ("youtube-video-video-1",)
    assert "multi_cluster_source_ids_unclustered" in evidence_map.agent_trace["contract_repairs"]


@pytest.mark.parametrize(
    "intent,match",
    [
        (
            {
                "clusters": [
                    {
                        "label": "Invented",
                        "summary": "Unknown source.",
                        "source_record_ids": ["youtube-video-invented"],
                    }
                ],
            },
            "unknown record IDs",
        ),
    ],
)
def test_market_researcher_rejects_broken_source_contracts(
    intent: dict[str, Any],
    match: str,
) -> None:
    profile, plan, catalog = _fixtures()

    with pytest.raises(TopicClusteringError, match=match):
        build_market_evidence_map(
            catalog,
            profile=profile,
            research_plan=plan,
            agent=FakeMarketResearcher(intent),
            options=TopicClusteringOptions(
                generated_at="2026-07-15T13:00:00Z",
                agent_fallback="block",
            ),
        )


def test_warn_policy_records_rejection_and_uses_deterministic_fallback() -> None:
    profile, plan, catalog = _fixtures()
    agent = FakeMarketResearcher(
        {
            "clusters": [
                {
                    "label": "Invented",
                    "summary": "Unknown source.",
                    "source_record_ids": ["unknown"],
                }
            ],
        }
    )

    evidence_map = build_market_evidence_map(
        catalog,
        profile=profile,
        research_plan=plan,
        agent=agent,
        options=TopicClusteringOptions(
            generated_at="2026-07-15T13:00:00Z",
            agent_fallback="warn",
        ),
    )

    assert evidence_map.agent_trace["status"] == "rejected"
    assert all(
        cluster.interpretation_source == "deterministic" for cluster in evidence_map.clusters
    )
    assert any("deterministic clustering used" in warning for warning in evidence_map.warnings)


def test_evidence_map_store_and_separate_discovery_export_round_trip(tmp_path: Path) -> None:
    profile, plan, catalog = _fixtures()
    channel = ChannelRef(root=tmp_path / "channels" / "demo", channel_id="demo")
    evidence_map = build_market_evidence_map(
        catalog,
        profile=profile,
        research_plan=plan,
        options=TopicClusteringOptions(generated_at="2026-07-15T13:00:00Z"),
    )

    path = write_market_evidence_map(channel, evidence_map)
    loaded = load_market_evidence_map(channel)
    discovery = evidence_map_to_discovery_result(evidence_map, catalog=catalog)
    discovery_path = write_market_discovery_result(channel, discovery)

    assert path.name == "evidence-map.json"
    assert loaded == evidence_map
    assert discovery_path == market_discovery_path(channel)
    assert not (channel.root / "cache" / "discovery" / "ideas.json").exists()
    payload = json.loads(discovery_path.read_text(encoding="utf-8"))
    assert payload["metadata"]["creator_selection_required"] is True
    assert payload["metadata"]["contains_derived_market_metrics"] is False
    assert payload["ideas"][0]["source_urls"]
    assert "score" not in json.dumps(payload).casefold()


def test_market_researcher_has_native_structured_output_schema() -> None:
    assert output_model_for_role("market_researcher") is MarketResearcherAgentOutput


def _fixtures() -> tuple[MarketProfile, Any, MarketEvidenceCatalog]:
    profile = MarketProfile(
        channel_id="demo",
        niche="practical personal finance",
        audience="working adults",
        formats=("long_form", "shorts", "live"),
        seed_topics=("hidden bank fees",),
        objectives=("Find source-rich editorial territory",),
    )
    plan = build_market_research_plan(
        profile,
        profile_source_path="strategy/market-profile.yaml",
        profile_source_sha256="profile-hash",
        access=MarketAnalysisAccess(mode="catalog", reason="test catalog mode"),
        public_api_key_configured=True,
        public_record_ttl_days=30,
        search_request_limit=100,
        data_request_limit=1_000,
        max_results_per_query=25,
        max_pages_per_query=1,
    )
    query_by_format = {query.content_format: query.query_id for query in plan.queries}
    lifecycle = PublicEvidenceLifecycle(
        retrieved_at="2026-07-15T12:00:00Z",
        refresh_by="2026-08-14T12:00:00Z",
        delete_by="2026-08-14T12:00:00Z",
    )
    videos = (
        _video(
            "video-1",
            title="Hidden bank fees explained",
            description="These fees quietly drain your paycheck every month.",
            duration="PT8M",
            lifecycle=lifecycle,
        ),
        _video(
            "video-2",
            title="Hidden bank fees cost families",
            description="A short look at recurring charges.",
            duration="PT55S",
            lifecycle=lifecycle,
        ),
        _video(
            "video-3",
            title="Live money questions answered",
            description="A completed public question and answer session.",
            duration="PT1H",
            lifecycle=lifecycle,
            live=True,
        ),
    )
    return (
        profile,
        plan,
        MarketEvidenceCatalog(
            scan_id="market-scan-test1234",
            channel_id="demo",
            profile_source_sha256="profile-hash",
            analysis_mode="catalog",
            generated_at="2026-07-15T12:00:00Z",
            expires_at="2026-08-14T12:00:00Z",
            manifest_path="cache/manifest.json",
            catalog_path="cache/catalog.json",
            videos=videos,
            channels=(),
            query_video_ids={
                query_by_format["long_form"]: ("video-1",),
                query_by_format["shorts"]: ("video-2",),
                query_by_format["live"]: ("video-3",),
            },
            tracked_channel_video_ids={},
        ),
    )


def _video(
    video_id: str,
    *,
    title: str,
    description: str,
    duration: str,
    lifecycle: PublicEvidenceLifecycle,
    live: bool = False,
) -> PublicVideoRecord:
    return PublicVideoRecord(
        record_id=f"youtube-video-{video_id}",
        video_id=video_id,
        channel_id=f"channel-{video_id}",
        title=title,
        description=description,
        published_at="2026-07-10T00:00:00Z",
        duration=duration,
        category_id="27",
        statistics={"viewCount": 100},
        source_url=f"https://www.youtube.com/watch?v={video_id}",
        lifecycle=lifecycle,
        has_live_streaming_details=live,
    )
