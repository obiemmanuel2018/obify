from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner

from obify.app.cli.main import cli
from obify.domain.channel_strategy import (
    ChannelStrategy,
    StrategyProvenance,
    TopicOpportunity,
)
from obify.domain.market_evidence import MarketEvidenceItem, MarketEvidenceMap, TopicCluster
from obify.domain.market_intelligence import (
    DerivedMetricsApproval,
    MarketAnalysisAccess,
)
from obify.domain.market_signals import MarketSignal, MarketSignalSet
from obify.domain.recommendations import NextVideoQueue
from obify.domain.youtube_intelligence import VideoPerformanceSnapshot
from obify.intelligence.channel.channel_memory import ChannelMemory
from obify.intelligence.market.analysis.decision_store import (
    load_market_opportunity_decision,
    write_market_opportunity_decision,
)
from obify.intelligence.market.analysis.evidence_store import write_market_evidence_map
from obify.intelligence.market.analysis.opportunity_decision import (
    MarketOpportunityDecisionError,
    MarketOpportunityDecisionOptions,
    build_market_opportunity_decision,
)
from obify.intelligence.market.analysis.signal_store import write_market_signal_set
from obify.intelligence.strategy.recommendation_queue import load_next_video_queue
from obify.intelligence.strategy.recommendations import (
    _is_excluded,
    _market_evidence_quality,
)
from obify.storage import ChannelRef


FAMILIES = (
    "market_interest",
    "breakout",
    "persistence",
    "saturation",
    "whitespace",
    "evidence_confidence",
)


def test_decision_returns_one_winner_two_alternatives_and_never_selects(
    tmp_path: Path,
) -> None:
    channel, memory, evidence_map, signal_set, access = _fixtures(tmp_path)

    first = build_market_opportunity_decision(
        channel,
        memory,
        evidence_map,
        signal_set,
        access=access,
        generated_at="2026-07-16T12:00:00Z",
    )
    second = build_market_opportunity_decision(
        channel,
        memory,
        evidence_map,
        signal_set,
        access=access,
        generated_at="2026-07-16T12:00:00Z",
    )

    decision = first.artifact.decision
    assert first == second
    assert decision.status == "recommended"
    assert decision.winner_bundle_id is not None
    assert len(decision.alternative_bundle_ids) == 2
    assert decision.creator_selection_required is True
    assert first.queue.selected_opportunity_id is None
    assert all(item.status != "selected" for item in first.queue.opportunities)
    assert first.queue.metadata["recommended_is_selected"] is False
    assert (
        first.queue.metadata["strongest_opportunity_id"]
        == first.artifact.assessments[0].opportunity_id
    )
    assert all(item.source_signal_ids for item in first.artifact.assessments)
    assert all(item.reasons for item in first.artifact.assessments)


def test_decision_requires_manual_review_without_two_credible_alternatives(
    tmp_path: Path,
) -> None:
    channel, memory, evidence_map, signal_set, access = _fixtures(tmp_path)
    keep_clusters = evidence_map.clusters[:2]
    keep_ids = {record_id for cluster in keep_clusters for record_id in cluster.source_record_ids}
    limited_map = replace(
        evidence_map,
        evidence_map_id="market-evidence-map-limited",
        clusters=keep_clusters,
        evidence_items=tuple(
            item for item in evidence_map.evidence_items if item.record_id in keep_ids
        ),
        unclustered_record_ids=(),
    )
    limited_signals = replace(
        signal_set,
        signal_set_id="market-signal-set-limited",
        evidence_map_id=limited_map.evidence_map_id,
        signals=tuple(
            signal
            for signal in signal_set.signals
            if signal.cluster_id in {cluster.cluster_id for cluster in keep_clusters}
        ),
    )

    result = build_market_opportunity_decision(
        channel,
        memory,
        limited_map,
        limited_signals,
        access=access,
        generated_at="2026-07-16T12:00:00Z",
    )

    assert result.artifact.decision.status == "manual_review"
    assert result.artifact.decision.winner_bundle_id is None
    assert "credible_alternative_depth" in result.artifact.decision.unknowns
    assert result.queue.metadata["strongest_opportunity_id"] is None


def test_decision_rejects_stale_or_unapproved_inputs(tmp_path: Path) -> None:
    channel, memory, evidence_map, signal_set, access = _fixtures(tmp_path)

    with pytest.raises(MarketOpportunityDecisionError, match="evidence map is stale"):
        build_market_opportunity_decision(
            channel,
            memory,
            evidence_map,
            signal_set,
            access=access,
            generated_at="2026-08-16T12:00:00Z",
        )
    with pytest.raises(MarketOpportunityDecisionError, match="approved analytics access"):
        build_market_opportunity_decision(
            channel,
            memory,
            evidence_map,
            signal_set,
            access=MarketAnalysisAccess(mode="catalog", reason="No approval"),
            generated_at="2026-07-16T12:00:00Z",
        )

    narrowed_access = replace(
        access,
        approval=replace(access.approval, approved_metric_families=("market_interest",)),
    )
    with pytest.raises(MarketOpportunityDecisionError, match="no longer permits"):
        build_market_opportunity_decision(
            channel,
            memory,
            evidence_map,
            signal_set,
            access=narrowed_access,
            generated_at="2026-07-16T12:00:00Z",
        )


def test_decision_preserves_an_explicit_selection_without_replacing_it(
    tmp_path: Path,
) -> None:
    channel, memory, evidence_map, signal_set, access = _fixtures(tmp_path)
    selected = TopicOpportunity(
        opportunity_id="manual-selected",
        topic="A creator-selected manual episode",
        status="selected",
    )
    existing = NextVideoQueue(
        channel_id=channel.channel_id,
        opportunities=(selected,),
        selected_opportunity_id=selected.opportunity_id,
    )

    result = build_market_opportunity_decision(
        channel,
        memory,
        evidence_map,
        signal_set,
        access=access,
        existing_queue=existing,
        generated_at="2026-07-16T12:00:00Z",
    )

    assert result.queue.selected_opportunity_id == selected.opportunity_id
    assert (
        next(
            item
            for item in result.queue.opportunities
            if item.opportunity_id == selected.opportunity_id
        ).status
        == "selected"
    )
    assert result.artifact.decision.creator_selection_required is True


def test_market_decision_store_round_trip_keeps_explanations(tmp_path: Path) -> None:
    channel, memory, evidence_map, signal_set, access = _fixtures(tmp_path)
    result = build_market_opportunity_decision(
        channel,
        memory,
        evidence_map,
        signal_set,
        access=access,
        generated_at="2026-07-16T12:00:00Z",
    )

    path = write_market_opportunity_decision(channel, result.artifact)
    loaded = load_market_opportunity_decision(channel)

    assert loaded == result.artifact
    assert path.exists()
    assert loaded is not None
    assert loaded.assessments[0].component_scores["market_strength"] > 0
    assert loaded.decision.winner_bundle_id == result.artifact.decision.winner_bundle_id


def test_close_scores_are_routed_to_manual_review(tmp_path: Path) -> None:
    channel, memory, evidence_map, signal_set, access = _fixtures(tmp_path)

    result = build_market_opportunity_decision(
        channel,
        memory,
        evidence_map,
        signal_set,
        access=access,
        generated_at="2026-07-16T12:00:00Z",
        options=MarketOpportunityDecisionOptions(minimum_recommendation_margin=0.9),
    )

    assert result.artifact.decision.status == "manual_review"
    assert "ranking_margin" in result.artifact.decision.unknowns


def test_duplicate_off_brand_and_format_checks_are_enforced(tmp_path: Path) -> None:
    channel, memory, evidence_map, signal_set, access = _fixtures(tmp_path)
    duplicate = TopicOpportunity(
        opportunity_id="existing-hidden-fees",
        topic="Hidden paycheck fees",
        angle="Small recurring fees draining paychecks",
        viewer_promise=(
            "Explain Hidden paycheck fees clearly and show what Working adults should understand or do."
        ),
        status="shortlisted",
    )
    existing = NextVideoQueue(
        channel_id=channel.channel_id,
        opportunities=(duplicate,),
    )
    constrained_memory = replace(
        memory,
        strategy=replace(
            memory.strategy,
            exclusions=("Overdraft charge chains",),
            preferred_formats=("short_form",),
        ),
    )

    result = build_market_opportunity_decision(
        channel,
        constrained_memory,
        evidence_map,
        signal_set,
        access=access,
        existing_queue=existing,
        generated_at="2026-07-16T12:00:00Z",
    )

    by_id = {item.opportunity_id: item for item in result.artifact.assessments}
    assert by_id["market-topic-cluster-hidden-fees"].eligibility == "rejected"
    assert by_id["market-topic-cluster-hidden-fees"].duplicate_of == duplicate.opportunity_id
    assert by_id["market-topic-cluster-overdrafts"].eligibility == "rejected"
    assert by_id["market-topic-cluster-subscriptions"].eligibility == "manual_review"
    assert result.artifact.decision.status == "manual_review"


def test_authorized_same_window_performance_is_optional_and_traceable(
    tmp_path: Path,
) -> None:
    channel, memory, evidence_map, signal_set, access = _fixtures(tmp_path)
    snapshots = (
        VideoPerformanceSnapshot(
            snapshot_id="snapshot-fees",
            channel_id="demo",
            video_id="owned-fees",
            title="Hidden paycheck fees explained",
            captured_at="2026-07-15T12:00:00Z",
            observation_window="first_7_days",
            views=10_000,
        ),
        VideoPerformanceSnapshot(
            snapshot_id="snapshot-subscriptions",
            channel_id="demo",
            video_id="owned-subscriptions",
            title="Forgotten subscription costs",
            captured_at="2026-07-15T12:00:00Z",
            observation_window="first_7_days",
            views=4_000,
        ),
        VideoPerformanceSnapshot(
            snapshot_id="snapshot-other",
            channel_id="demo",
            video_id="owned-other",
            title="Household budgeting basics",
            captured_at="2026-07-15T12:00:00Z",
            observation_window="first_7_days",
            views=2_000,
        ),
    )

    result = build_market_opportunity_decision(
        channel,
        memory,
        evidence_map,
        signal_set,
        access=access,
        performance_snapshots=snapshots,
        generated_at="2026-07-16T12:00:00Z",
    )

    fees = next(
        item
        for item in result.artifact.assessments
        if item.opportunity_id == "market-topic-cluster-hidden-fees"
    )
    assert fees.component_scores["performance_affinity"] > 0
    assert fees.source_performance_snapshot_ids == ("snapshot-fees",)
    assert "snapshot-fees" in result.artifact.metadata["authorized_performance_snapshot_ids"]
    assert "authorized_same_window_performance" not in fees.unknowns


def test_strategy_recommend_cli_uses_phase25_and_does_not_select(tmp_path: Path) -> None:
    channel, _memory, evidence_map, signal_set, _access = _fixtures(tmp_path)
    channel.strategy_dir.mkdir(parents=True)
    channel.default_strategy_path.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "document_version": 1,
                "channel_id": "demo",
                "channel_promise": "Explain hidden household costs and financial traps clearly.",
                "target_audience": "Working adults",
                "content_pillars": ["Hidden fees", "Everyday financial traps"],
                "preferred_formats": ["long_form"],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    write_market_evidence_map(channel, evidence_map)
    write_market_signal_set(channel, signal_set)
    approval_path = tmp_path / "approval.yaml"
    approval_path.write_text(
        """\
schema_version: 1
approval_id: approval-2026
api_project_id: api-project-1
approved_use_case: Creator market analytics
effective_date: 2026-06-01
policy_version: youtube-derived-metrics-2026-06
source_reference: compliance/approval.pdf
approved_metric_families:
  - market_interest
  - breakout
  - persistence
  - saturation
  - whitespace
  - evidence_confidence
statistical_retention_days: 1095
metadata_refresh_days: 30
status: active
""",
        encoding="utf-8",
    )
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {tmp_path.as_posix()}\n"
        "youtube:\n"
        "  public:\n"
        f"    approval_path: {approval_path.as_posix()}\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "strategy",
            "recommend",
            "demo",
            "--generated-at",
            "2026-07-16T12:00:00Z",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "market decision: recommended" in result.output
    assert "selection changed: no" in result.output
    assert "selected: none" in result.output
    queue = load_next_video_queue(channel)
    assert queue is not None
    assert queue.selected_opportunity_id is None
    assert queue.metadata["market_decision_status"] == "recommended"
    assert load_market_opportunity_decision(channel) is not None


def test_channel_exclusion_matches_core_three_word_phrase(tmp_path: Path) -> None:
    _channel, memory, _evidence_map, _signal_set, _access = _fixtures(tmp_path)
    memory = replace(
        memory,
        strategy=replace(memory.strategy, exclusions=("Forex trading speculation",)),
    )
    opportunity = TopicOpportunity(
        opportunity_id="forex-losses",
        topic="Forex trading losses and risk-control education",
    )

    assert _is_excluded(opportunity, memory)


def test_market_quality_gate_rejects_weak_deterministic_labels(tmp_path: Path) -> None:
    _channel, memory, _evidence_map, _signal_set, _access = _fixtures(tmp_path)
    opportunity = TopicOpportunity(
        opportunity_id="weak-label",
        topic="guide credit 2026",
        metadata={
            "candidate_source": "market_evidence",
            "interpretation_source": "deterministic",
            "source_record_ids": ("record-1", "record-2", "record-3"),
        },
    )

    quality = _market_evidence_quality(opportunity, memory)

    assert quality.topic_label_quality == "weak"
    assert quality.rejection_reason == "weak_deterministic_label"


def test_market_quality_gate_requires_specialized_channel_context(tmp_path: Path) -> None:
    _channel, memory, _evidence_map, _signal_set, _access = _fixtures(tmp_path)
    memory = replace(
        memory,
        strategy=replace(
            memory.strategy,
            channel_promise=(
                "Reveal the hidden systems and costs affecting people whose money crosses borders."
            ),
            target_audience="Immigrants, expats, and globally mobile people",
            content_pillars=(
                "Cross-border money costs",
                "International banking and payment systems",
            ),
        ),
    )
    metadata = {
        "candidate_source": "market_evidence",
        "interpretation_source": "agent",
        "source_record_ids": ("record-1", "record-2", "record-3"),
    }
    broad = TopicOpportunity(
        opportunity_id="broad-bank-fees",
        topic="General hidden bank fees",
        angle="Common deductions that reduce a household budget",
        metadata=metadata,
    )
    specific = TopicOpportunity(
        opportunity_id="cross-border-fees",
        topic="Cross-border exchange-rate costs for immigrant families",
        angle="How currency conversion quietly reduces money sent abroad",
        metadata=metadata,
    )

    broad_quality = _market_evidence_quality(broad, memory)
    specific_quality = _market_evidence_quality(specific, memory)

    assert broad_quality.rejection_reason == "insufficient_channel_specificity"
    assert broad_quality.channel_specificity_matches == ()
    assert specific_quality.rejection_reason is None
    assert {"cross border", "exchange rate", "immigrant", "abroad"} <= set(
        specific_quality.channel_specificity_matches
    )


def test_exclusion_aliases_reject_trader_topics(tmp_path: Path) -> None:
    _channel, memory, _evidence_map, _signal_set, _access = _fixtures(tmp_path)
    memory = replace(
        memory,
        strategy=replace(memory.strategy, exclusions=("Forex trading speculation",)),
    )
    opportunity = TopicOpportunity(
        opportunity_id="trader-losses",
        topic="Trader loss narratives and psychology",
    )

    assert _is_excluded(opportunity, memory)


def test_strategy_recommend_cli_uses_catalog_evidence_without_fake_approval(
    tmp_path: Path,
) -> None:
    channel, _memory, evidence_map, _signal_set, _access = _fixtures(tmp_path)
    thin_cluster = replace(
        evidence_map.clusters[0],
        source_record_ids=(evidence_map.clusters[0].source_record_ids[0],),
        interpretation_source="deterministic",
    )
    evidence_map = replace(
        evidence_map,
        evidence_map_id="market-evidence-map-catalog-only",
        clusters=(thin_cluster, *evidence_map.clusters[1:]),
        unclustered_record_ids=(
            *evidence_map.unclustered_record_ids,
            *evidence_map.clusters[0].source_record_ids[1:],
        ),
    )
    channel.strategy_dir.mkdir(parents=True)
    channel.default_strategy_path.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "document_version": 1,
                "channel_id": "demo",
                "channel_promise": "Explain hidden household costs and financial traps clearly.",
                "target_audience": "Working adults",
                "content_pillars": ["Hidden fees", "Everyday financial traps"],
                "preferred_formats": ["long_form"],
                "exclusions": ["Overdraft charge chains"],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    write_market_evidence_map(channel, evidence_map)
    catalog_path = (
        channel.root
        / "cache"
        / "intelligence"
        / "public-youtube"
        / "scans"
        / evidence_map.scan_id
        / "catalog.json"
    )
    catalog_path.parent.mkdir(parents=True, exist_ok=True)
    catalog_path.write_text(
        json.dumps(
            {
                "scan_id": evidence_map.scan_id,
                "channel_id": channel.channel_id,
                "profile_source_sha256": "profile-hash",
                "analysis_mode": "catalog",
                "generated_at": evidence_map.generated_at,
                "expires_at": evidence_map.expires_at,
                "manifest_path": "cache/manifest.json",
                "catalog_path": str(catalog_path),
                "videos": [],
                "channels": [],
                "query_video_ids": {},
                "tracked_channel_video_ids": {},
                "contains_derived_market_metrics": False,
            }
        ),
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        [
            "--content-root",
            str(tmp_path),
            "strategy",
            "recommend",
            "demo",
            "--generated-at",
            "2026-07-16T12:00:00Z",
        ],
    )

    assert result.exit_code == 0, result.output
    assert "market evidence: catalog-only qualitative shortlist" in result.output
    assert "derived YouTube metrics: none" in result.output
    assert "qualitative decision: manual_review" in result.output
    assert "top review candidate:" in result.output
    assert "selected: none" in result.output
    queue = load_next_video_queue(channel)
    assert queue is not None
    assert queue.metadata["recommendation_mode"] == "catalog_qualitative"
    assert queue.metadata["contains_derived_market_metrics"] is False
    assert queue.metadata["qualitative_decision_status"] == "manual_review"
    assert queue.metadata["qualitative_top_candidate_id"]
    assert queue.metadata["strongest_opportunity_id"] is None
    market_candidates = [
        item
        for item in queue.opportunities
        if item.metadata.get("candidate_source") == "market_evidence"
    ]
    assert market_candidates
    assert all(item.metadata.get("cluster_id") for item in market_candidates)
    excluded = next(item for item in market_candidates if item.topic == "Overdraft charge chains")
    assert excluded.status == "rejected"
    assert excluded.metadata["rejection_reason"] == "channel_exclusion"
    thin = next(item for item in market_candidates if item.topic == "Hidden paycheck fees")
    assert thin.status == "rejected"
    assert thin.metadata["rejection_reason"] == "insufficient_source_breadth"
    assert load_market_opportunity_decision(channel) is None


def test_no_usable_approved_market_values_is_insufficient_evidence(tmp_path: Path) -> None:
    channel, memory, evidence_map, signal_set, access = _fixtures(tmp_path)
    unavailable = replace(
        signal_set,
        signal_set_id="market-signal-set-insufficient",
        signals=tuple(
            replace(
                signal,
                status="insufficient_evidence",
                value=None,
                interpretation="Insufficient evidence.",
            )
            for signal in signal_set.signals
        ),
    )

    result = build_market_opportunity_decision(
        channel,
        memory,
        evidence_map,
        unavailable,
        access=access,
        generated_at="2026-07-16T12:00:00Z",
    )

    assert result.artifact.decision.status == "insufficient_evidence"
    assert result.artifact.decision.winner_bundle_id is None
    assert result.artifact.decision.unknowns == ("approved_market_evidence",)
    assert result.queue.metadata["strongest_opportunity_id"] is None


def _fixtures(
    tmp_path: Path,
) -> tuple[
    ChannelRef,
    ChannelMemory,
    MarketEvidenceMap,
    MarketSignalSet,
    MarketAnalysisAccess,
]:
    channel = ChannelRef(root=tmp_path / "channels" / "demo", channel_id="demo")
    channel.root.mkdir(parents=True)
    strategy = ChannelStrategy(
        channel_id="demo",
        channel_promise="Explain hidden household costs and financial traps clearly.",
        target_audience="Working adults",
        content_pillars=("Hidden fees", "Everyday financial traps", "Household costs"),
        preferred_formats=("long_form",),
        priorities=("Concrete financial consequences",),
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
    labels = (
        ("hidden-fees", "Hidden paycheck fees", "Small recurring fees draining paychecks"),
        ("subscriptions", "Forgotten subscription costs", "Recurring subscription traps"),
        ("overdrafts", "Overdraft charge chains", "How one shortfall creates several fees"),
    )
    items = tuple(
        MarketEvidenceItem(
            record_id=f"record-{cluster_index}-{record_index}",
            video_id=f"video-{cluster_index}-{record_index}",
            channel_id=f"public-channel-{record_index}",
            title=f"Public source {cluster_index} {record_index}",
            description="Public description",
            published_at="2026-07-10T12:00:00Z",
            source_url=f"https://youtube.com/watch?v={cluster_index}{record_index}",
            query_ids=(f"query-{cluster_index}-{record_index}",),
            content_format="long_form",
        )
        for cluster_index in range(1, 4)
        for record_index in range(1, 4)
    )
    clusters = tuple(
        TopicCluster(
            cluster_id=f"topic-cluster-{slug}",
            label=label,
            summary=summary,
            source_record_ids=tuple(
                item.record_id for item in items if item.record_id.startswith(f"record-{index}-")
            ),
            counter_evidence_record_ids=(),
            query_ids=tuple(f"query-{index}-{record_index}" for record_index in range(1, 4)),
            channel_ids=tuple(f"public-channel-{record_index}" for record_index in range(1, 4)),
            content_formats=("long_form",),
            audience_phrases=(summary,),
            interpretation_source="agent",
        )
        for index, (slug, label, summary) in enumerate(labels, start=1)
    )
    evidence_map = MarketEvidenceMap(
        evidence_map_id="market-evidence-map-phase25",
        scan_id="market-scan-phase25",
        channel_id="demo",
        generated_at="2026-07-15T12:00:00Z",
        expires_at="2026-08-14T12:00:00Z",
        analysis_version="market-evidence-map-v1",
        clusters=clusters,
        evidence_items=items,
        unclustered_record_ids=(),
        warnings=(),
    )
    approval = DerivedMetricsApproval(
        approval_id="approval-2026",
        api_project_id="api-project-1",
        approved_use_case="Creator market analytics",
        effective_date="2026-06-01",
        policy_version="youtube-derived-metrics-2026-06",
        source_reference="compliance/approval.pdf",
        approved_metric_families=FAMILIES,
        statistical_retention_days=1_095,
        metadata_refresh_days=30,
    )
    access = MarketAnalysisAccess(
        mode="approved_analytics",
        reason="Active test approval",
        approval=approval,
    )
    strengths = (0.95, 0.62, 0.42)
    signals = tuple(
        _signal(
            cluster,
            family,
            value=(0.15 if family == "saturation" else strengths[index]),
            index=index,
        )
        for index, cluster in enumerate(clusters)
        for family in FAMILIES
    )
    signal_set = MarketSignalSet(
        signal_set_id="market-signal-set-phase25",
        channel_id="demo",
        scan_id=evidence_map.scan_id,
        evidence_map_id=evidence_map.evidence_map_id,
        metric_families=FAMILIES,
        signals=signals,
        generated_at="2026-07-15T12:00:00Z",
        expires_at="2026-08-14T12:00:00Z",
        delete_by="2029-07-14T12:00:00Z",
        analysis_version="market-signals-v1",
        youtube_derived_metrics_approval_id=approval.approval_id,
        youtube_api_project_id=approval.api_project_id,
        youtube_policy_version=approval.policy_version,
    )
    return channel, memory, evidence_map, signal_set, access


def _signal(
    cluster: TopicCluster,
    family: str,
    *,
    value: float,
    index: int,
) -> MarketSignal:
    return MarketSignal(
        signal_id=f"market-signal-{cluster.cluster_id}-{family}",
        cluster_id=cluster.cluster_id,
        metric_family=family,
        status="available",
        value=value,
        unit="index_0_1",
        interpretation=f"Test {family} interpretation.",
        formula_id=f"formula-{family}",
        formula_version="1.0.0",
        source_record_ids=cluster.source_record_ids,
        counter_evidence_record_ids=(),
        inputs={"fixture_index": index},
        warnings=(),
        generated_at="2026-07-15T12:00:00Z",
        expires_at="2026-08-14T12:00:00Z",
        delete_by="2029-07-14T12:00:00Z",
        youtube_derived_metrics_approval_id="approval-2026",
        youtube_api_project_id="api-project-1",
        youtube_policy_version="youtube-derived-metrics-2026-06",
    )
