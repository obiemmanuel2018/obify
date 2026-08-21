from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import yaml
from click.testing import CliRunner

from obify.app.cli.main import cli
from obify.domain import (
    AudienceQuestion,
    ChannelStrategy,
    PackagingPattern,
    RetentionLesson,
    StrategyProvenance,
    TopicMapEntry,
    TopicOpportunity,
)
from obify.intelligence import (
    ChannelMemory,
    build_strategy_quality_report,
    strategy_quality_payload,
)
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.stages import ChannelStrategyStage
from obify.pipeline.contracts.state import PipelineState
from obify.quality.strategy_review import strategy_quality_review_findings
from obify.storage import ChannelRef


def test_strategy_quality_distinguishes_provenance_classes() -> None:
    opportunity = _opportunity(
        evidence_ids=("research:fee-table",),
        metadata={"reviewed_at": "2026-07-01"},
    )
    report = build_strategy_quality_report(
        _memory(opportunities=(opportunity,), selected=opportunity.opportunity_id),
        opportunity=opportunity,
        reference_date=date(2026, 7, 15),
    )
    payload = strategy_quality_payload(report)

    assert report.status == "ready"
    assert all(report.checks.values())
    assert payload["counts"]["fact"] == 1
    assert payload["counts"]["inference"] == 1
    assert payload["counts"]["creative_judgment"] == 2
    assert payload["counts"]["missing_evidence"] == 0


def test_strategy_quality_reports_all_six_advisory_dimensions() -> None:
    selected = _opportunity(
        opportunity_id="daily-market-news",
        topic="Daily market news",
        must_cover_evidence=("Current market movement",),
        confidence=0.9,
        metadata={
            "reviewed_at": "2025-01-01",
            "scorecard": {"unknown_factors": ["timeliness", "audience_demand"]},
        },
    )
    duplicate = _opportunity(
        opportunity_id="market-news-daily",
        topic="Daily market news",
        confidence=0.7,
    )
    memory = _memory(
        opportunities=(selected, duplicate),
        selected=selected.opportunity_id,
        topics=(TopicMapEntry(topic_id="market-news", topic="Daily market news", status="avoid"),),
        packaging=(
            PackagingPattern(
                pattern_id="one-video-rule",
                statement="Always use one shocking number.",
                confidence=0.9,
                evidence_ids=("episode:001",),
                status="accepted",
                metadata={"reviewed_at": "2025-01-01", "sample_size": 1},
            ),
        ),
        retention=(
            RetentionLesson(
                lesson_id="fast-cuts",
                statement="Fast cuts improve every video.",
                confidence=0.4,
                status="accepted",
                metadata={"reviewed_at": "not-a-date"},
            ),
        ),
        questions=(
            AudienceQuestion(
                question_id="daily-price",
                question="What moved today?",
                status="accepted",
            ),
        ),
    )

    report = build_strategy_quality_report(
        memory,
        opportunity=selected,
        reference_date=date(2026, 7, 15),
    )

    assert report.status == "advisory"
    assert set(report.checks) == {
        "evidence_coverage",
        "freshness",
        "confidence",
        "duplication",
        "contradiction",
        "overfitting",
    }
    assert not any(report.checks.values())
    codes = {item.code for item in report.findings}
    assert "opportunity_evidence_unbound" in codes
    assert "opportunity_freshness_stale" in codes
    assert "retention_lesson_confidence_low" in codes
    assert "opportunity_duplicate" in codes
    assert "opportunity_strategy_contradiction" in codes
    assert "packaging_pattern_single_example_overfit" in codes
    assert any(item.classification == "missing_evidence" for item in report.provenance)


def test_strategy_stage_attaches_quality_report_and_review_warnings(tmp_path: Path) -> None:
    channel, episode = _write_channel(tmp_path)

    state = ChannelStrategyStage().run(
        PipelineContext(project_root=episode, episode_id=episode.name),
        PipelineState(),
    )

    report = state.artifacts["strategy_quality_report"]
    assert report.opportunity_id == "fee-chain"
    assert report.status == "advisory"
    review_findings = strategy_quality_review_findings(report)
    assert review_findings
    assert all(item.severity == "warning" for item in review_findings)


def test_strategy_review_cli_prints_human_and_json_reports(tmp_path: Path) -> None:
    channel, _ = _write_channel(tmp_path)
    runner = CliRunner()
    base = ["--content-root", str(channel.root.parents[1]), "strategy", "review", "demo"]

    human = runner.invoke(cli, base)
    structured = runner.invoke(cli, [*base, "--json"])

    assert human.exit_code == 0, human.output
    assert "strategy quality: demo (advisory)" in human.output
    assert "provenance:" in human.output
    assert structured.exit_code == 0, structured.output
    payload = json.loads(structured.output)
    assert payload["channel_id"] == "demo"
    assert payload["opportunity_id"] == "fee-chain"
    assert set(payload["checks"]) == {
        "evidence_coverage",
        "freshness",
        "confidence",
        "duplication",
        "contradiction",
        "overfitting",
    }


def _memory(
    *,
    opportunities: tuple[TopicOpportunity, ...],
    selected: str | None,
    topics: tuple[TopicMapEntry, ...] = (),
    packaging: tuple[PackagingPattern, ...] = (),
    retention: tuple[RetentionLesson, ...] = (),
    questions: tuple[AudienceQuestion, ...] = (),
) -> ChannelMemory:
    provenance = StrategyProvenance(
        source_path="strategy/channel-strategy.yaml",
        source_sha256="abc123",
        schema_version=1,
        channel_id="demo",
    )
    return ChannelMemory(
        strategy=ChannelStrategy(
            channel_id="demo",
            channel_promise="Explain hidden household costs.",
            target_audience="Working adults",
            content_pillars=("Everyday economic traps",),
            exclusions=("Daily market news",),
        ),
        opportunities=opportunities,
        selected_opportunity_id=selected,
        provenance=provenance,
        topics=topics,
        packaging_patterns=packaging,
        retention_lessons=retention,
        audience_questions=questions,
        source_provenance=(provenance,),
        memory_version="memory-v1",
    )


def _opportunity(
    *,
    opportunity_id: str = "fee-chain",
    topic: str = "The real cost of one late payment",
    must_cover_evidence: tuple[str, ...] = ("A sourced fee calculation",),
    evidence_ids: tuple[str, ...] = (),
    confidence: float | None = 0.8,
    metadata: dict | None = None,
) -> TopicOpportunity:
    return TopicOpportunity(
        opportunity_id=opportunity_id,
        topic=topic,
        viewer_promise="Trace the full cost and show where it can be stopped.",
        title_directions=("Why One Late Payment Costs More Than You Think",),
        thumbnail_concept="One fee splitting into three charges.",
        opening_contract="Open on the first fee becoming a larger total.",
        payoff="Reveal the point that prevents the next charge.",
        must_cover_evidence=must_cover_evidence,
        evidence_ids=evidence_ids,
        confidence=confidence,
        status="selected",
        metadata=metadata or {},
    )


def _write_channel(tmp_path: Path) -> tuple[ChannelRef, Path]:
    channel_root = tmp_path / "content" / "channels" / "demo"
    episode = channel_root / "videos" / "episode-001"
    episode.mkdir(parents=True)
    channel = ChannelRef(root=channel_root, channel_id="demo")
    channel.strategy_dir.mkdir(parents=True)
    opportunity = _opportunity(confidence=None, metadata={})
    channel.default_strategy_path.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "document_version": 1,
                "channel_id": "demo",
                "channel_promise": "Explain hidden household costs.",
                "target_audience": "Working adults",
                "content_pillars": ["Everyday economic traps"],
                "selected_opportunity_id": opportunity.opportunity_id,
                "opportunities": [
                    {
                        "opportunity_id": opportunity.opportunity_id,
                        "topic": opportunity.topic,
                        "viewer_promise": opportunity.viewer_promise,
                        "must_cover_evidence": list(opportunity.must_cover_evidence),
                        "status": "selected",
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return channel, episode
