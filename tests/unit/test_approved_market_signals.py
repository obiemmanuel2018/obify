from __future__ import annotations

import json
from dataclasses import asdict, replace
from pathlib import Path

import pytest
from click.testing import CliRunner

from obify.app.cli.main import cli
from obify.domain.market_catalog import MarketEvidenceCatalog
from obify.domain.market_evidence import (
    MarketEvidenceItem,
    MarketEvidenceMap,
    TopicCluster,
)
from obify.domain.market_intelligence import (
    DerivedMetricsApproval,
    MarketAnalysisAccess,
    MarketProfile,
    PublicEvidenceLifecycle,
    PublicVideoRecord,
)
from obify.intelligence.market.operations.compliance import (
    MarketComplianceError,
    load_derived_metrics_approval,
)
from obify.intelligence.market.analysis.evidence_store import write_market_evidence_map
from obify.intelligence.market.collection.profile import load_market_profile
from obify.intelligence.market.collection.query_plan import build_market_research_plan
from obify.intelligence.market.analysis.signal_store import (
    load_market_signal_set,
    write_market_signal_set,
)
from obify.intelligence.market.analysis.signals import (
    MarketSignalError,
    build_market_signal_set,
)
from obify.intelligence.market.collection.store import market_store_paths
from obify.storage import ChannelRef


ALL_FAMILIES = (
    "market_interest",
    "breakout",
    "persistence",
    "saturation",
    "whitespace",
    "evidence_confidence",
)


def test_approved_signals_are_deterministic_source_linked_and_not_a_recommendation() -> None:
    profile, catalog, evidence_map, access = _fixtures()

    first = build_market_signal_set(
        catalog,
        evidence_map,
        profile=profile,
        access=access,
        generated_at="2026-07-15T12:00:00Z",
    )
    second = build_market_signal_set(
        catalog,
        evidence_map,
        profile=profile,
        access=access,
        generated_at="2026-07-15T12:00:00Z",
    )

    assert first == second
    assert first.metric_families == ALL_FAMILIES
    assert len(first.signals) == 12
    assert first.contains_derived_market_metrics is True
    assert first.recommendation_ready is False
    assert first.creator_selection_required is True
    assert first.youtube_derived_metrics_approval_id == "approval-2026"
    assert first.expires_at == evidence_map.expires_at
    assert first.delete_by > first.expires_at
    assert all(signal.formula_version == "1.0.0" for signal in first.signals)
    assert all(signal.source_record_ids for signal in first.signals)
    assert all("not a YouTube metric" in signal.disclosure for signal in first.signals)

    by_coordinate = {(signal.cluster_id, signal.metric_family): signal for signal in first.signals}
    cluster = evidence_map.clusters[0]
    assert by_coordinate[(cluster.cluster_id, "market_interest")].value is not None
    assert by_coordinate[(cluster.cluster_id, "breakout")].value == 0.25
    assert by_coordinate[(cluster.cluster_id, "persistence")].value == 1.0
    assert by_coordinate[(cluster.cluster_id, "whitespace")].value is not None


def test_signal_expiry_never_exceeds_shorter_approved_retention() -> None:
    profile, catalog, evidence_map, access = _fixtures()
    short_access = replace(
        access,
        approval=replace(access.approval, statistical_retention_days=1),
    )

    signal_set = build_market_signal_set(
        catalog,
        evidence_map,
        profile=profile,
        access=short_access,
        generated_at="2026-07-15T12:00:00Z",
    )

    assert signal_set.expires_at == signal_set.delete_by == "2026-07-16T12:00:00Z"
    assert signal_set.metadata["source_metadata_expires_at"] == evidence_map.expires_at


def test_signals_fail_closed_in_catalog_mode_and_for_catalog_only_scans() -> None:
    profile, catalog, evidence_map, _access = _fixtures()
    catalog_access = MarketAnalysisAccess(mode="catalog", reason="No approval configured")

    with pytest.raises(MarketComplianceError, match="unavailable in catalog mode"):
        build_market_signal_set(
            catalog,
            evidence_map,
            profile=profile,
            access=catalog_access,
            metric_families=("market_interest",),
            generated_at="2026-07-15T12:00:00Z",
        )

    with pytest.raises(MarketSignalError, match="not collected in approved analytics mode"):
        build_market_signal_set(
            replace(catalog, analysis_mode="catalog"),
            evidence_map,
            profile=profile,
            access=_access,
            metric_families=("market_interest",),
            generated_at="2026-07-15T12:00:00Z",
        )


def test_signals_reject_approval_project_mismatch_and_unapproved_family() -> None:
    profile, catalog, evidence_map, access = _fixtures()

    with pytest.raises(MarketSignalError, match="approval ID does not match"):
        build_market_signal_set(
            replace(catalog, youtube_derived_metrics_approval_id="another-approval"),
            evidence_map,
            profile=profile,
            access=access,
            metric_families=("market_interest",),
            generated_at="2026-07-15T12:00:00Z",
        )
    with pytest.raises(MarketSignalError, match="API project does not match"):
        build_market_signal_set(
            replace(catalog, youtube_api_project_id="another-project"),
            evidence_map,
            profile=profile,
            access=access,
            metric_families=("market_interest",),
            generated_at="2026-07-15T12:00:00Z",
        )

    limited_approval = replace(access.approval, approved_metric_families=("market_interest",))
    with pytest.raises(MarketSignalError, match="does not permit metric family"):
        build_market_signal_set(
            catalog,
            evidence_map,
            profile=profile,
            access=replace(access, approval=limited_approval),
            metric_families=("breakout",),
            generated_at="2026-07-15T12:00:00Z",
        )


def test_missing_statistics_are_insufficient_and_concentrated_confidence_is_capped() -> None:
    profile, catalog, evidence_map, access = _fixtures()
    no_statistics = replace(
        catalog,
        videos=tuple(replace(video, statistics={}) for video in catalog.videos),
    )
    interest = build_market_signal_set(
        no_statistics,
        evidence_map,
        profile=profile,
        access=access,
        metric_families=("market_interest",),
        generated_at="2026-07-15T12:00:00Z",
    )
    assert all(signal.status == "insufficient_evidence" for signal in interest.signals)
    assert all(signal.value is None for signal in interest.signals)

    first_item = evidence_map.evidence_items[0]
    concentrated_cluster = TopicCluster(
        cluster_id="topic-cluster-concentrated",
        label="Concentrated evidence",
        summary="Only one source supports this topic.",
        source_record_ids=(first_item.record_id,),
        counter_evidence_record_ids=(),
        query_ids=(first_item.query_ids[0],),
        channel_ids=(first_item.channel_id,),
        content_formats=(first_item.content_format,),
    )
    concentrated_map = replace(
        evidence_map,
        evidence_map_id="market-evidence-map-concentrated",
        clusters=(concentrated_cluster,),
        unclustered_record_ids=tuple(item.record_id for item in evidence_map.evidence_items[1:]),
    )
    confidence = build_market_signal_set(
        catalog,
        concentrated_map,
        profile=profile,
        access=access,
        metric_families=("evidence_confidence",),
        generated_at="2026-07-15T12:00:00Z",
    ).signals[0]
    assert confidence.value is not None
    assert confidence.value <= 0.49
    assert "source_or_channel_concentration_cap_0.49" in confidence.inputs["caps_applied"]


def test_signal_store_round_trip_contains_no_source_metadata(tmp_path: Path) -> None:
    profile, catalog, evidence_map, access = _fixtures()
    channel = ChannelRef(root=tmp_path / "channels" / "demo", channel_id="demo")
    signal_set = build_market_signal_set(
        catalog,
        evidence_map,
        profile=profile,
        access=access,
        generated_at="2026-07-15T12:00:00Z",
    )

    path = write_market_signal_set(channel, signal_set)
    loaded = load_market_signal_set(channel)
    raw = path.read_text(encoding="utf-8")

    assert loaded == signal_set
    assert "fees quietly drain your paycheck" not in raw.casefold()
    assert '"title"' not in raw
    assert '"description"' not in raw
    assert signal_set.youtube_derived_metrics_approval_id in raw


def test_approval_retention_cannot_exceed_36_month_limit(tmp_path: Path) -> None:
    path = tmp_path / "approval.yaml"
    _write_approval(path, retention_days=1_096)

    with pytest.raises(MarketComplianceError, match="between 1 and 1095"):
        load_derived_metrics_approval(path)


def test_research_plan_carries_exact_approval_identity() -> None:
    profile, _catalog, _evidence_map, access = _fixtures()

    plan = build_market_research_plan(
        profile,
        profile_source_path="strategy/market-profile.yaml",
        profile_source_sha256="profile-hash",
        access=access,
        public_api_key_configured=True,
        public_record_ttl_days=30,
        search_request_limit=100,
        data_request_limit=1_000,
        max_results_per_query=25,
    )

    assert plan.youtube_derived_metrics_approval_id == "approval-2026"
    assert plan.youtube_api_project_id == "api-project-1"
    assert plan.approved_metric_families == ALL_FAMILIES
    assert plan.youtube_policy_version == "youtube-derived-metrics-2026-06"


def test_market_signals_cli_uses_existing_evidence_and_makes_no_api_request(
    tmp_path: Path,
) -> None:
    profile, catalog, evidence_map, _access = _fixtures()
    root = tmp_path / "content" / "channels" / "demo"
    (root / "strategy").mkdir(parents=True)
    channel = ChannelRef(root=root, channel_id="demo")
    (channel.strategy_dir / "market-profile.yaml").write_text(
        """\
schema_version: 1
channel_id: demo
niche: practical personal finance
audience: working adults
horizon_days: 90
seed_topics: [hidden bank fees]
objectives: [Find source-rich editorial territory]
""",
        encoding="utf-8",
    )
    loaded = load_market_profile(channel)
    assert loaded is not None
    catalog = replace(catalog, profile_source_sha256=loaded.source_sha256)
    current = market_store_paths(channel).current
    current.parent.mkdir(parents=True)
    current.write_text(json.dumps(asdict(catalog)), encoding="utf-8")
    write_market_evidence_map(channel, evidence_map)
    approval_path = tmp_path / "approval.yaml"
    _write_approval(approval_path)
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {channel.root.parents[1].as_posix()}\n"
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
            "discover",
            "market-signals",
            "demo",
            "--metric",
            "market_interest",
            "--metric",
            "evidence_confidence",
            "--generated-at",
            "2026-07-15T12:00:00Z",
            "--json",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["signal_set"]["metric_families"] == [
        "market_interest",
        "evidence_confidence",
    ]
    assert payload["signal_set"]["recommendation_ready"] is False
    assert Path(payload["signal_set_path"]).exists()


def _fixtures() -> tuple[
    MarketProfile,
    MarketEvidenceCatalog,
    MarketEvidenceMap,
    MarketAnalysisAccess,
]:
    profile = MarketProfile(
        channel_id="demo",
        niche="practical personal finance",
        audience="working adults",
        horizon_days=90,
        seed_topics=("hidden bank fees",),
        objectives=("Find source-rich editorial territory",),
    )
    approval = DerivedMetricsApproval(
        approval_id="approval-2026",
        api_project_id="api-project-1",
        approved_use_case="Market analytics for creator topic research",
        effective_date="2026-06-01",
        policy_version="youtube-derived-metrics-2026-06",
        source_reference="compliance/youtube-approval.pdf",
        approved_metric_families=ALL_FAMILIES,
        statistical_retention_days=1_095,
        metadata_refresh_days=30,
    )
    access = MarketAnalysisAccess(
        mode="approved_analytics",
        reason="Active test approval",
        approval=approval,
    )
    lifecycle = PublicEvidenceLifecycle(
        retrieved_at="2026-07-15T12:00:00Z",
        refresh_by="2026-08-14T12:00:00Z",
        delete_by="2026-08-14T12:00:00Z",
    )
    ages = (5, 10, 35, 65, 8, 15, 40, 70)
    views = (10_000, 8_000, 5_000, 3_000, 500, 400, 300, 200)
    dates = (
        "2026-07-10T12:00:00Z",
        "2026-07-05T12:00:00Z",
        "2026-06-10T12:00:00Z",
        "2026-05-11T12:00:00Z",
        "2026-07-07T12:00:00Z",
        "2026-06-30T12:00:00Z",
        "2026-06-05T12:00:00Z",
        "2026-05-06T12:00:00Z",
    )
    videos = tuple(
        PublicVideoRecord(
            record_id=f"youtube-video-{index}",
            video_id=f"video-{index}",
            channel_id=f"channel-{(index - 1) % 3 + 1}" if index <= 4 else "channel-4",
            title=f"Public money topic {index}",
            description=(
                "These fees quietly drain your paycheck each month."
                if index <= 4
                else "A different public finance question."
            ),
            published_at=dates[index - 1],
            duration="PT8M",
            category_id="27",
            statistics={"viewCount": views[index - 1]},
            source_url=f"https://www.youtube.com/watch?v=video-{index}",
            lifecycle=lifecycle,
        )
        for index, _age in enumerate(ages, start=1)
    )
    evidence_items = tuple(
        MarketEvidenceItem(
            record_id=video.record_id,
            video_id=video.video_id,
            channel_id=video.channel_id,
            title=video.title,
            description=video.description,
            published_at=video.published_at,
            source_url=video.source_url,
            query_ids=(f"query-{min(index, 5)}",),
            content_format="long_form",
        )
        for index, video in enumerate(videos, start=1)
    )
    first_ids = tuple(item.record_id for item in evidence_items[:4])
    second_ids = tuple(item.record_id for item in evidence_items[4:])
    clusters = (
        TopicCluster(
            cluster_id="topic-cluster-fees",
            label="Hidden fee pressure",
            summary="Recurring charges affecting working adults.",
            source_record_ids=first_ids,
            counter_evidence_record_ids=(second_ids[0],),
            query_ids=("query-1", "query-2", "query-3"),
            channel_ids=("channel-1", "channel-2", "channel-3"),
            content_formats=("long_form",),
            audience_phrases=("fees quietly drain your paycheck",),
            interpretation_source="market_researcher_agent",
        ),
        TopicCluster(
            cluster_id="topic-cluster-other",
            label="Other finance questions",
            summary="A separate set of current questions.",
            source_record_ids=second_ids,
            counter_evidence_record_ids=(),
            query_ids=("query-4", "query-5"),
            channel_ids=("channel-4",),
            content_formats=("long_form",),
        ),
    )
    catalog = MarketEvidenceCatalog(
        scan_id="market-scan-approved1234",
        channel_id="demo",
        profile_source_sha256="profile-hash",
        analysis_mode="approved_analytics",
        generated_at="2026-07-15T12:00:00Z",
        expires_at="2026-08-14T12:00:00Z",
        manifest_path="cache/manifest.json",
        catalog_path="cache/catalog.json",
        videos=videos,
        channels=(),
        query_video_ids={},
        tracked_channel_video_ids={},
        youtube_derived_metrics_approval_id="approval-2026",
        youtube_api_project_id="api-project-1",
        youtube_policy_version="youtube-derived-metrics-2026-06",
        approved_metric_families=ALL_FAMILIES,
    )
    evidence_map = MarketEvidenceMap(
        evidence_map_id="market-evidence-map-approved1234",
        scan_id=catalog.scan_id,
        channel_id="demo",
        generated_at="2026-07-15T12:00:00Z",
        expires_at="2026-08-14T12:00:00Z",
        analysis_version="market-evidence-map-v1",
        clusters=clusters,
        evidence_items=evidence_items,
        unclustered_record_ids=(),
        warnings=(),
    )
    return profile, catalog, evidence_map, access


def _write_approval(path: Path, *, retention_days: int = 1_095) -> None:
    path.write_text(
        """\
schema_version: 1
approval_id: approval-2026
api_project_id: api-project-1
approved_use_case: Market analytics for creator topic research
effective_date: 2026-06-01
policy_version: youtube-derived-metrics-2026-06
source_reference: compliance/youtube-approval.pdf
approved_metric_families:
  - market_interest
  - breakout
  - persistence
  - saturation
  - whitespace
  - evidence_confidence
"""
        f"statistical_retention_days: {retention_days}\n"
        "metadata_refresh_days: 30\n"
        "status: active\n",
        encoding="utf-8",
    )
