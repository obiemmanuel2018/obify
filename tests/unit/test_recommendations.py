from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from obify.app.cli.main import cli
from obify.domain import TopicOpportunity, VideoPerformanceSnapshot
from obify.domain.market_intelligence import MarketAnalysisAccess
from obify.intelligence import (
    RecommendationOptions,
    RecommendationQueueVersionConflict,
    TopicReference,
    build_next_video_recommendations,
    load_channel_memory,
    load_discovery_result,
    load_next_video_queue,
    score_topic_opportunity,
    select_next_video_opportunity,
    write_next_video_queue,
)
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages import ChannelStrategyStage
from obify.intelligence.strategy.recommendation_service import build_channel_recommendations
from obify.storage import ChannelRef


def test_own_channel_reference_rejects_an_exact_published_topic(tmp_path: Path) -> None:
    channel, _episode = _create_channel(tmp_path)
    memory = load_channel_memory(channel)
    assert memory is not None
    topic = "You are losing more than $200 every time you send money home"

    scored, scorecard = score_topic_opportunity(
        TopicOpportunity(opportunity_id="repeat-upload", topic=topic),
        memory=memory,
        references=(
            TopicReference(
                reference_id="youtube-own:published-video",
                text=topic,
                source="own_channel_upload",
                coverage_text=topic,
            ),
        ),
    )

    assert scored.status == "rejected"
    assert scorecard.duplicate_of == "youtube-own:published-video"
    assert scorecard.closest_reference_source == "own_channel_upload"
    assert scorecard.closest_reference_similarity == 1.0
    assert scorecard.coverage_classification == "repeat"
    assert scorecard.coverage_reference_id == "youtube-own:published-video"


def test_own_channel_coverage_preserves_a_distinct_adjacent_angle(tmp_path: Path) -> None:
    channel, _episode = _create_channel(tmp_path)
    memory = load_channel_memory(channel)
    assert memory is not None
    reference = TopicReference(
        reference_id="youtube-own:remittance-costs",
        text="You are losing more than $200 every time you send money home",
        source="own_channel_upload",
        coverage_text=(
            "You send money abroad and see a small transfer fee. This video reveals "
            "the hidden costs, exchange-rate loss, timing, and what your family receives. "
            "Remittances international transfers currency exchange."
        ),
    )

    scored, scorecard = score_topic_opportunity(
        TopicOpportunity(
            opportunity_id="remittance-app-comparison",
            topic="Remittance app costs and exchange-rate markups",
            angle="Compare apps and show which markup each provider applies.",
        ),
        memory=memory,
        references=(reference,),
    )

    assert scored.status != "rejected"
    assert scorecard.coverage_classification == "adjacent"
    assert scorecard.coverage_reference_id == reference.reference_id
    assert scorecard.coverage_overlap is not None
    assert scorecard.coverage_overlap >= 0.4
    assert "markups" in scorecard.coverage_differentiation_terms
    assert "own-channel coverage=adjacent" in scorecard.rationale


def test_loads_existing_discovery_artifact_without_provider_call(tmp_path: Path) -> None:
    channel, _ = _create_channel(tmp_path)
    _write_discovery(channel)

    result = load_discovery_result(channel)

    assert result is not None
    assert result.channel_id == "demo"
    assert result.ideas[0].idea_id == "idea-hidden-fees"
    assert result.ideas[0].metadata["score"] == 0.88


def test_scoring_is_deterministic_and_records_unknown_factors(tmp_path: Path) -> None:
    channel, _ = _create_channel(tmp_path)
    memory = load_channel_memory(channel)
    assert memory is not None
    opportunity = TopicOpportunity(
        opportunity_id="manual-fees",
        topic="The hidden cost of late payment fees",
        angle="Trace how one late payment becomes several charges.",
        viewer_promise="Show the complete fee chain.",
        title_directions=("Why One Late Payment Costs More Than You Think",),
    )

    first, first_scorecard = score_topic_opportunity(opportunity, memory=memory)
    second, second_scorecard = score_topic_opportunity(opportunity, memory=memory)

    assert first.overall_score == second.overall_score
    assert first_scorecard == second_scorecard
    assert "timeliness" in first_scorecard.unknown_factors
    assert first.metadata["scorecard"]["overall_score"] == first.overall_score


def test_duplicate_opportunity_is_rejected_with_traceable_reference(
    tmp_path: Path,
) -> None:
    channel, _ = _create_channel(tmp_path)
    memory = load_channel_memory(channel)
    assert memory is not None
    opportunity = TopicOpportunity(
        opportunity_id="duplicate-fees",
        topic="Why one late payment costs more than you think",
        angle="",
    )
    reference = TopicReference(
        reference_id="episode:late-payment",
        text="Why one late payment costs more than you think",
        source="episode",
    )

    scored, scorecard = score_topic_opportunity(
        opportunity,
        memory=memory,
        references=(reference,),
        duplicate_threshold=0.8,
    )

    assert scored.status == "rejected"
    assert scored.overall_score == 0
    assert scorecard.duplicate_of == "episode:late-payment"
    assert scorecard.duplicate_similarity == 1


def test_recommendations_rank_inputs_but_do_not_select_automatically(
    tmp_path: Path,
) -> None:
    channel, _ = _create_channel(tmp_path)
    _write_discovery(channel)
    _write_topic_map(channel)
    memory = load_channel_memory(channel)
    discovery = load_discovery_result(channel)
    assert memory is not None
    assert discovery is not None

    first = build_next_video_recommendations(
        channel,
        memory,
        discovery=discovery,
        options=RecommendationOptions(shortlist_size=3),
    )
    second = build_next_video_recommendations(
        channel,
        memory,
        discovery=discovery,
        options=RecommendationOptions(shortlist_size=3),
    )

    assert first.selected_opportunity_id is None
    assert all(item.status != "selected" for item in first.opportunities)
    assert any(item.status == "shortlisted" for item in first.opportunities)
    assert [
        (item.opportunity_id, item.overall_score, item.confidence, item.status)
        for item in first.opportunities
    ] == [
        (item.opportunity_id, item.overall_score, item.confidence, item.status)
        for item in second.opportunities
    ]


def test_queue_versions_history_and_requires_explicit_selection(tmp_path: Path) -> None:
    channel, _ = _create_channel(tmp_path)
    _write_discovery(channel)
    memory = load_channel_memory(channel)
    discovery = load_discovery_result(channel)
    assert memory is not None
    queue = build_next_video_recommendations(channel, memory, discovery=discovery)

    persisted = write_next_video_queue(channel, queue, expected_version=0)
    opportunity_id = next(
        item.opportunity_id for item in persisted.opportunities if item.status == "shortlisted"
    )
    selected = select_next_video_opportunity(channel, opportunity_id)

    assert persisted.document_version == 1
    assert selected.document_version == 2
    assert selected.selected_opportunity_id == opportunity_id
    assert (
        next(
            item.status for item in selected.opportunities if item.opportunity_id == opportunity_id
        )
        == "selected"
    )
    assert len(tuple((channel.strategy_dir / "history").glob("next-video-queue.v1.*.yaml"))) == 1
    with pytest.raises(RecommendationQueueVersionConflict):
        write_next_video_queue(channel, selected, expected_version=1)


def test_cli_recommend_select_and_stage_handoff(tmp_path: Path) -> None:
    channel, episode = _create_channel(tmp_path)
    _write_discovery(channel)
    content_root = channel.root.parents[1]
    runner = CliRunner()

    recommend = runner.invoke(
        cli,
        ["--content-root", str(content_root), "strategy", "recommend", "demo"],
    )

    assert recommend.exit_code == 0, recommend.output
    assert "selected: none" in recommend.output
    assert "next: obify strategy select demo <opportunity-id>" in recommend.output
    queue = load_next_video_queue(channel)
    assert queue is not None
    first_ranked = [
        (item.opportunity_id, item.overall_score, item.rationale, item.status)
        for item in queue.opportunities
    ]

    repeated = runner.invoke(
        cli,
        ["--content-root", str(content_root), "strategy", "recommend", "demo"],
    )

    assert repeated.exit_code == 0, repeated.output
    queue = load_next_video_queue(channel)
    assert queue is not None
    assert [
        (item.opportunity_id, item.overall_score, item.rationale, item.status)
        for item in queue.opportunities
    ] == first_ranked
    opportunity_id = next(
        item.opportunity_id for item in queue.opportunities if item.status == "shortlisted"
    )

    select = runner.invoke(
        cli,
        [
            "--content-root",
            str(content_root),
            "strategy",
            "select",
            "demo",
            opportunity_id,
        ],
    )

    assert select.exit_code == 0, select.output
    assert f"opportunity selected: {opportunity_id}" in select.output
    result = ChannelStrategyStage().run(
        PipelineContext(project_root=episode, episode_id=episode.name),
        PipelineState(),
    )
    assert result.artifacts["selected_topic_opportunity"].opportunity_id == opportunity_id
    assert result.artifacts["episode_strategy_brief"].opportunity_id == opportunity_id
    assert result.artifacts["channel_memory"].recommendation_queue is not None


def test_channel_recommendation_cache_invalidates_when_episode_is_added(
    tmp_path: Path,
) -> None:
    channel, _ = _create_channel(tmp_path)
    _write_discovery(channel)
    memory = load_channel_memory(channel)
    discovery = load_discovery_result(channel)
    assert memory is not None
    assert discovery is not None
    access = MarketAnalysisAccess(mode="catalog", reason="test")

    first = build_channel_recommendations(
        channel,
        memory,
        evidence_map=None,
        signal_set=None,
        access=access,
        discovery=discovery,
        market=False,
    )
    reused = build_channel_recommendations(
        channel,
        memory,
        evidence_map=None,
        signal_set=None,
        access=access,
        discovery=discovery,
        market=False,
    )
    assert reused.reused is True

    episode = channel.root / "videos" / "hidden-paycheck-fees"
    episode.mkdir()
    (episode / "input.md").write_text(
        "# The Hidden Fees Quietly Draining Your Paycheck\n\n"
        "Topic: recurring paycheck fees and how to stop them.\n",
        encoding="utf-8",
    )

    refreshed = build_channel_recommendations(
        channel,
        memory,
        evidence_map=None,
        signal_set=None,
        access=access,
        discovery=discovery,
        market=False,
    )

    assert refreshed.reused is False
    assert refreshed.queue.metadata["input_fingerprint"] != first.queue.metadata["input_fingerprint"]
    repeated = next(
        item
        for item in refreshed.queue.opportunities
        if item.topic == "The Hidden Fees Quietly Draining Your Paycheck"
    )
    assert repeated.status == "rejected"
    assert repeated.metadata["scorecard"]["coverage_reference_id"] == (
        "episode:hidden-paycheck-fees"
    )


def test_saved_backlog_choice_is_removed_from_future_recommendations(tmp_path: Path) -> None:
    channel, _ = _create_channel(tmp_path)
    _write_discovery(channel)
    memory = load_channel_memory(channel)
    discovery = load_discovery_result(channel)
    assert memory is not None
    assert discovery is not None
    access = MarketAnalysisAccess(mode="catalog", reason="test")
    first = build_channel_recommendations(
        channel,
        memory,
        evidence_map=None,
        signal_set=None,
        access=access,
        discovery=discovery,
        market=False,
    )
    chosen = next(item for item in first.queue.opportunities if item.status == "shortlisted")
    (channel.strategy_dir / "content-backlog.yaml").write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "document_version": 1,
                "channel_id": channel.channel_id,
                "active_opportunity_id": chosen.opportunity_id,
                "items": [
                    {
                        "opportunity_id": chosen.opportunity_id,
                        "preview_id": "preview-1",
                        "evidence_map_id": "map-1",
                        "topic": chosen.topic,
                        "starting_title": chosen.title_directions[0],
                        "viewer_promise": chosen.viewer_promise or "Explain the hidden cost.",
                        "saved_at": "2026-07-22T00:00:00Z",
                        "status": "saved",
                        "episode_ids": [],
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    refreshed = build_channel_recommendations(
        channel,
        memory,
        evidence_map=None,
        signal_set=None,
        access=access,
        discovery=discovery,
        market=False,
    )

    assert refreshed.reused is False
    assert chosen.opportunity_id not in {
        item.opportunity_id for item in refreshed.queue.opportunities
    }
    assert refreshed.queue.metadata["excluded_opportunity_count"] == 1


def test_channel_recommendation_cache_invalidates_for_new_owner_analytics(
    tmp_path: Path,
) -> None:
    channel, _ = _create_channel(tmp_path)
    _write_discovery(channel)
    memory = load_channel_memory(channel)
    discovery = load_discovery_result(channel)
    assert memory is not None
    assert discovery is not None
    access = MarketAnalysisAccess(mode="catalog", reason="test")

    def snapshots(sync_id: str, captured_at: str) -> tuple[VideoPerformanceSnapshot, ...]:
        return tuple(
            VideoPerformanceSnapshot(
                snapshot_id=f"{sync_id}-{index}",
                channel_id="demo",
                video_id=f"video-{index}",
                title=f"Hidden household cost {index}",
                captured_at=captured_at,
                observation_window="rolling_90_days",
                views=100 * index,
                watch_time_hours=10 * index,
                average_percentage_viewed=0.4 + index / 20,
                subscribers_gained=index,
                source_type="youtube_analytics_api",
                metadata={"sync_id": sync_id},
            )
            for index in range(1, 4)
        )

    first = build_channel_recommendations(
        channel,
        memory,
        evidence_map=None,
        signal_set=None,
        access=access,
        performance_snapshots=snapshots("sync-1", "2026-07-20T00:00:00Z"),
        discovery=discovery,
        market=False,
    )
    reused = build_channel_recommendations(
        channel,
        memory,
        evidence_map=None,
        signal_set=None,
        access=access,
        performance_snapshots=snapshots("sync-1", "2026-07-20T00:00:00Z"),
        discovery=discovery,
        market=False,
    )
    refreshed = build_channel_recommendations(
        channel,
        memory,
        evidence_map=None,
        signal_set=None,
        access=access,
        performance_snapshots=snapshots("sync-2", "2026-07-21T00:00:00Z"),
        discovery=discovery,
        market=False,
    )

    assert first.reused is False
    assert reused.reused is True
    assert refreshed.reused is False
    assert (
        refreshed.queue.metadata["owner_performance_profile_id"]
        != first.queue.metadata["owner_performance_profile_id"]
    )

def _create_channel(tmp_path: Path) -> tuple[ChannelRef, Path]:
    channel_root = tmp_path / "content" / "channels" / "demo"
    episode = channel_root / "videos" / "episode-001"
    episode.mkdir(parents=True)
    channel = ChannelRef(root=channel_root, channel_id="demo")
    channel.strategy_dir.mkdir(parents=True)
    channel.default_strategy_path.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "document_version": 1,
                "channel_id": "demo",
                "channel_promise": "Explain hidden household costs clearly.",
                "target_audience": "Working adults",
                "content_pillars": ["Everyday economic traps", "Hidden fees"],
                "priorities": ["Concrete financial consequences"],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return channel, episode


def _write_discovery(channel: ChannelRef) -> None:
    path = channel.root / "cache" / "discovery" / "ideas.json"
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "channel_id": channel.channel_id,
                "prompt": "Find hidden household costs",
                "ideas": [
                    {
                        "idea_id": "idea-hidden-fees",
                        "title": "The Hidden Fees Quietly Draining Your Paycheck",
                        "summary": "Reveal recurring charges and show how to stop them.",
                        "angle": "Follow one paycheck through a month of invisible fees.",
                        "source_urls": ["https://example.com/fees"],
                        "metadata": {"score": 0.88, "provider_rank": 1},
                    },
                    {
                        "idea_id": "idea-subscriptions",
                        "title": "Why Forgotten Subscriptions Cost More Than You Think",
                        "summary": "Calculate the annual cost of small recurring charges.",
                        "metadata": {"score": 0.73, "provider_rank": 2},
                    },
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def _write_topic_map(channel: ChannelRef) -> None:
    (channel.strategy_dir / "topic-map.yaml").write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "document_version": 1,
                "topics": [
                    {
                        "topic_id": "emergency-costs",
                        "topic": "Emergency expense chains",
                        "audience_need": "Understand why one surprise bill creates several costs.",
                        "angles": ["Trace the compounding cost step by step."],
                        "priority": 0.8,
                        "status": "active",
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
