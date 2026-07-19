from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from click.testing import CliRunner

from obify.app.cli.main import cli
from obify.domain.market_decisions import (
    MarketOpportunityDecisionArtifact,
    OpportunityCandidateAssessment,
)
from obify.domain.market_evidence import MarketEvidenceItem, MarketEvidenceMap, TopicCluster
from obify.domain.market_intelligence import (
    OpportunityEvidenceBundle,
    VideoOpportunityDecision,
)
from obify.domain.market_signals import MarketSignal, MarketSignalSet
from obify.domain.recommendations import NextVideoQueue
from obify.domain.youtube_intelligence import VideoPerformanceSnapshot
from obify.intelligence.market.operations.validation import (
    MarketValidationError,
    build_market_calibration_report,
    build_market_pilot_outcome,
    build_market_stability_report,
    capture_market_decision_replay,
    verify_market_decision_replay,
)
from obify.intelligence.market.analysis.decision_store import write_market_opportunity_decision
from obify.intelligence.market.analysis.evidence_store import write_market_evidence_map
from obify.intelligence.market.analysis.signal_store import write_market_signal_set
from obify.intelligence.market.operations.validation_store import (
    load_market_pilot_outcomes,
    load_market_replay_fixture,
    write_market_pilot_outcome,
    write_market_replay_fixture,
)
from obify.storage import ChannelRef


NOW = "2026-07-16T12:00:00Z"
EXPIRES = "2026-08-01T12:00:00Z"
DELETE_BY = "2026-08-15T12:00:00Z"


def test_replay_fixture_is_deterministic_and_detects_changed_inputs(tmp_path: Path) -> None:
    _channel, artifact, evidence_map, signal_set, _queue = _fixtures(tmp_path)

    first = capture_market_decision_replay(
        artifact, evidence_map, signal_set, captured_at=NOW
    )
    second = capture_market_decision_replay(
        artifact, evidence_map, signal_set, captured_at=NOW
    )

    assert first == second
    assert first.replay_match_status == "matched"
    assert first.formula_versions == ("obify.market_interest:v1",)
    assert first.weight_profile_id.startswith("market-weights-")
    assert verify_market_decision_replay(first, artifact, evidence_map, signal_set) == ()

    changed = replace(artifact, metadata={**artifact.metadata, "minimum_confidence": 0.7})
    failures = verify_market_decision_replay(first, changed, evidence_map, signal_set)
    assert failures == ("Replay decision hash differs from the captured fixture.",)


def test_stability_perturbs_recorded_weights_without_changing_them(tmp_path: Path) -> None:
    _channel, artifact, evidence_map, signal_set, _queue = _fixtures(tmp_path)
    fixture = capture_market_decision_replay(
        artifact, evidence_map, signal_set, captured_at=NOW
    )

    report = build_market_stability_report(
        fixture,
        perturbation_fraction=0.10,
        generated_at=NOW,
    )

    assert report.status == "stable"
    assert report.leader_retention_rate == 1.0
    assert report.changes_decision_weights is False
    assert len(report.scenarios) == 10
    assert fixture.decision_weights == artifact.metadata["decision_weights"]


def test_pilot_outcome_requires_explicit_selection_and_comparable_baseline(
    tmp_path: Path,
) -> None:
    _channel, artifact, _evidence_map, _signal_set, queue = _fixtures(tmp_path)
    snapshots = _snapshots()

    outcome = build_market_pilot_outcome(
        artifact,
        queue,
        snapshots,
        opportunity_id="opportunity-a",
        video_id="pilot-video",
        primary_metric="views",
        recorded_at=NOW,
    )

    assert outcome.verdict == "above_baseline"
    assert outcome.relative_delta == 0.5
    assert outcome.baseline_sample_size == 2
    assert outcome.selection_was_explicit is True
    assert outcome.was_engine_winner is True

    with pytest.raises(MarketValidationError, match="explicitly selected"):
        build_market_pilot_outcome(
            artifact,
            replace(queue, selected_opportunity_id="opportunity-b"),
            snapshots,
            opportunity_id="opportunity-a",
            video_id="pilot-video",
            primary_metric="views",
            recorded_at=NOW,
        )


def test_calibration_refuses_one_channel_and_tracks_versions(tmp_path: Path) -> None:
    _channel, artifact, _evidence_map, _signal_set, queue = _fixtures(tmp_path)
    base = build_market_pilot_outcome(
        artifact,
        queue,
        _snapshots(),
        opportunity_id="opportunity-a",
        video_id="pilot-video",
        primary_metric="views",
        recorded_at=NOW,
    )
    one_channel = tuple(
        replace(base, outcome_id=f"market-outcome-one-{index:02d}") for index in range(10)
    )
    blocked = build_market_calibration_report(one_channel, generated_at=NOW)
    assert blocked.status == "insufficient_evidence"
    assert "channels" in blocked.warnings[-1]

    cross_channel = tuple(
        replace(
            base,
            outcome_id=f"market-outcome-cross-{index:02d}",
            channel_id=f"channel-{index % 3}",
            confidence_at_decision=0.9,
        )
        for index in range(10)
    )
    calibrated = build_market_calibration_report(cross_channel, generated_at=NOW)
    assert calibrated.status == "calibrated"
    assert calibrated.channel_count == 3
    assert calibrated.brier_score == 0.01
    assert calibrated.changes_decision_weights is False
    assert calibrated.versions[0].weight_profile_id == base.weight_profile_id


def test_replay_and_outcome_store_round_trip_and_outcomes_are_immutable(
    tmp_path: Path,
) -> None:
    channel, artifact, evidence_map, signal_set, queue = _fixtures(tmp_path)
    fixture = capture_market_decision_replay(
        artifact, evidence_map, signal_set, captured_at=NOW
    )
    outcome = build_market_pilot_outcome(
        artifact,
        queue,
        _snapshots(),
        opportunity_id="opportunity-a",
        video_id="pilot-video",
        primary_metric="views",
        recorded_at=NOW,
    )

    write_market_replay_fixture(channel, fixture)
    write_market_pilot_outcome(channel, outcome)

    assert load_market_replay_fixture(channel) == fixture
    assert load_market_pilot_outcomes(channel) == (outcome,)
    assert write_market_pilot_outcome(channel, outcome).exists()
    with pytest.raises(ValueError, match="immutable"):
        write_market_pilot_outcome(
            channel,
            replace(outcome, relative_delta=0.75),
        )


def test_market_validate_cli_writes_read_only_validation_report(tmp_path: Path) -> None:
    channel, artifact, evidence_map, signal_set, _queue = _fixtures(tmp_path)
    write_market_opportunity_decision(channel, artifact)
    write_market_evidence_map(channel, evidence_map)
    write_market_signal_set(channel, signal_set)

    result = CliRunner().invoke(
        cli,
        [
            "--content-root",
            str(tmp_path),
            "strategy",
            "market-validate",
            channel.channel_id,
            "--generated-at",
            NOW,
            "--json",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["replay"]["replay_match_status"] == "matched"
    assert payload["stability"]["status"] == "stable"
    assert payload["production_triggered"] is False
    assert payload["publishing_triggered"] is False
    assert (channel.analytics_dir / "market-validation" / "current-validation.json").exists()

    replayed = CliRunner().invoke(
        cli,
        [
            "--content-root",
            str(tmp_path),
            "strategy",
            "market-validate",
            channel.channel_id,
            "--replay-id",
            payload["replay"]["replay_id"],
            "--generated-at",
            NOW,
            "--json",
        ],
    )

    assert replayed.exit_code == 0, replayed.output
    replayed_payload = json.loads(replayed.output)
    assert replayed_payload["replay"]["decision_id"] == artifact.decision.decision_id
    assert replayed_payload["replay"]["scan_id"] == evidence_map.scan_id
    assert replayed_payload["replay"]["signal_set_id"] == signal_set.signal_set_id


def _fixtures(
    tmp_path: Path,
) -> tuple[
    ChannelRef,
    MarketOpportunityDecisionArtifact,
    MarketEvidenceMap,
    MarketSignalSet,
    NextVideoQueue,
]:
    channel = ChannelRef(root=tmp_path / "channels" / "money", channel_id="money")
    channel.root.mkdir(parents=True)
    records = tuple(
        MarketEvidenceItem(
            record_id=f"record-{letter}",
            video_id=f"video-{letter}",
            channel_id=f"source-{letter}",
            title=f"Public reference {letter}",
            description="Reference description",
            published_at="2026-07-01T00:00:00Z",
            source_url=f"https://youtube.com/watch?v={letter}",
            query_ids=("query-1",),
            content_format="long_form",
        )
        for letter in ("a", "b", "c")
    )
    evidence_map = MarketEvidenceMap(
        evidence_map_id="market-evidence-map-phase27",
        scan_id="market-scan-phase27",
        channel_id=channel.channel_id,
        generated_at=NOW,
        expires_at=EXPIRES,
        analysis_version="market-evidence-v1",
        clusters=tuple(
            TopicCluster(
                cluster_id=f"cluster-{letter}",
                label=f"Topic {letter}",
                summary="Source-linked topic",
                source_record_ids=(f"record-{letter}",),
                counter_evidence_record_ids=(),
                query_ids=("query-1",),
                channel_ids=(f"source-{letter}",),
                content_formats=("long_form",),
            )
            for letter in ("a", "b", "c")
        ),
        evidence_items=records,
        unclustered_record_ids=(),
        warnings=(),
    )
    signal = MarketSignal(
        signal_id="signal-a",
        cluster_id="cluster-a",
        metric_family="market_interest",
        status="available",
        value=0.8,
        unit="index_0_1",
        interpretation="Approved market interest",
        formula_id="obify.market_interest",
        formula_version="v1",
        source_record_ids=("record-a",),
        counter_evidence_record_ids=(),
        inputs={},
        warnings=(),
        generated_at=NOW,
        expires_at=EXPIRES,
        delete_by=DELETE_BY,
        youtube_derived_metrics_approval_id="approval-1",
        youtube_api_project_id="project-1",
        youtube_policy_version="policy-1",
    )
    signal_set = MarketSignalSet(
        signal_set_id="market-signal-set-phase27",
        channel_id=channel.channel_id,
        scan_id=evidence_map.scan_id,
        evidence_map_id=evidence_map.evidence_map_id,
        metric_families=("market_interest",),
        signals=(signal,),
        generated_at=NOW,
        expires_at=EXPIRES,
        delete_by=DELETE_BY,
        analysis_version="market-signals-v1",
        youtube_derived_metrics_approval_id="approval-1",
        youtube_api_project_id="project-1",
        youtube_policy_version="policy-1",
    )
    weights = {
        "channel_fit": 0.35,
        "market_strength": 0.30,
        "evidence_quality": 0.15,
        "performance_affinity": 0.10,
        "feasibility": 0.10,
    }
    scores = (0.90, 0.70, 0.50)
    assessments = tuple(
        OpportunityCandidateAssessment(
            opportunity_id=f"opportunity-{letter}",
            bundle_id=f"bundle-{letter}",
            rank=index,
            eligibility="eligible",
            component_scores={key: score for key in weights},
            penalties={},
            overall_score=score,
            confidence=0.9,
            reasons=("Fixture score",),
            unknowns=(),
            source_signal_ids=("signal-a",),
            source_performance_snapshot_ids=(),
        )
        for index, (letter, score) in enumerate(zip(("a", "b", "c"), scores), start=1)
    )
    bundles = tuple(
        OpportunityEvidenceBundle(
            bundle_id=f"bundle-{letter}",
            opportunity_id=f"opportunity-{letter}",
            source_record_ids=(f"record-{letter}",),
            facts=("Public record exists",),
            inferences=("Topic may fit",),
            creative_judgments=("Differentiate for this channel",),
            counter_evidence=(),
            generated_at=NOW,
            expires_at=EXPIRES,
            analysis_version="market-bundle-v1",
            youtube_derived_metrics_approval_id="approval-1",
        )
        for letter in ("a", "b", "c")
    )
    decision = VideoOpportunityDecision(
        decision_id="market-decision-phase27",
        channel_id=channel.channel_id,
        status="recommended",
        winner_bundle_id="bundle-a",
        alternative_bundle_ids=("bundle-b", "bundle-c"),
        rationale="Fixture winner",
        confidence=0.9,
        unknowns=(),
        generated_at=NOW,
        expires_at=EXPIRES,
        analysis_version="market-opportunity-decision-v1",
    )
    artifact = MarketOpportunityDecisionArtifact(
        decision=decision,
        bundles=bundles,
        assessments=assessments,
        evidence_map_id=evidence_map.evidence_map_id,
        signal_set_id=signal_set.signal_set_id,
        source_memory_version="memory-v1",
        generated_at=NOW,
        expires_at=EXPIRES,
        delete_by=DELETE_BY,
        analysis_version="market-opportunity-decision-v1",
        youtube_derived_metrics_approval_id="approval-1",
        metadata={
            "decision_weights": weights,
            "minimum_confidence": 0.55,
            "minimum_recommendation_margin": 0.03,
        },
    )
    queue = NextVideoQueue(
        channel_id=channel.channel_id,
        opportunities=(),
        selected_opportunity_id="opportunity-a",
        metadata={"market_decision_id": decision.decision_id},
    )
    return channel, artifact, evidence_map, signal_set, queue


def _snapshots() -> tuple[VideoPerformanceSnapshot, ...]:
    return (
        VideoPerformanceSnapshot(
            snapshot_id="snapshot-pilot",
            channel_id="money",
            video_id="pilot-video",
            captured_at=NOW,
            observation_window="first_7_days",
            views=150,
        ),
        VideoPerformanceSnapshot(
            snapshot_id="snapshot-base-a",
            channel_id="money",
            video_id="baseline-a",
            captured_at=NOW,
            observation_window="first_7_days",
            views=80,
        ),
        VideoPerformanceSnapshot(
            snapshot_id="snapshot-base-b",
            channel_id="money",
            video_id="baseline-b",
            captured_at=NOW,
            observation_window="first_7_days",
            views=120,
        ),
    )
