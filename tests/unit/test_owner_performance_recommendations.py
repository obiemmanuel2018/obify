from __future__ import annotations

from obify.domain import NextVideoQueue, TopicOpportunity, VideoPerformanceSnapshot
from obify.intelligence.strategy.owner_performance import (
    OWNER_PERFORMANCE_MAX_WEIGHT,
    apply_owner_performance_to_queue,
    assess_owner_performance,
    build_owner_performance_profile,
)
from obify.intelligence.youtube.owner import (
    OwnerAudienceGeographySnapshot,
    OwnerCountryMetric,
)


def test_profile_uses_only_latest_comparable_sync_cohort() -> None:
    snapshots = (
        _snapshot("old-a", "old-sync", "2026-07-01T00:00:00Z", "Old topic", 900),
        _snapshot("new-a", "new-sync", "2026-07-20T00:00:00Z", "US bank fees", 100),
        _snapshot("new-b", "new-sync", "2026-07-20T00:00:00Z", "Money transfer fees", 200),
        _snapshot("new-c", "new-sync", "2026-07-20T00:00:00Z", "Exchange rates", 300),
    )

    profile = build_owner_performance_profile(snapshots)

    assert profile.status == "ready"
    assert profile.source_snapshot_ids == ("new-a", "new-b", "new-c")
    assert profile.baseline_metrics["views"] == 200


def test_candidate_fit_uses_multiple_channel_relative_metrics_and_geography() -> None:
    snapshots = (
        _snapshot("fees-a", "sync", "2026-07-20T00:00:00Z", "US hidden bank fees", 800),
        _snapshot("fees-b", "sync", "2026-07-20T00:00:00Z", "Bank fees abroad", 600),
        _snapshot("rates", "sync", "2026-07-20T00:00:00Z", "Exchange rate basics", 100),
        _snapshot("budget", "sync", "2026-07-20T00:00:00Z", "Moving budget", 120),
    )
    geography = OwnerAudienceGeographySnapshot(
        snapshot_id="geo-1",
        channel_id="demo",
        youtube_channel_id="UC123",
        captured_at="2026-07-20T00:00:00Z",
        start_date="2026-04-22",
        end_date="2026-07-20",
        observation_window="rolling_90_days",
        countries=(OwnerCountryMetric(country_code="US", views=700, view_share=0.7),),
    )
    profile = build_owner_performance_profile(snapshots, geography=geography)

    assessment = assess_owner_performance(
        TopicOpportunity(
            opportunity_id="us-fees",
            topic="Hidden US bank fees",
            angle="What newcomers pay after opening an American bank account",
            viewer_promise="Avoid common banking charges in the United States",
        ),
        profile,
    )

    assert assessment.status == "applied"
    assert len(assessment.supporting_snapshot_ids) == 2
    assert assessment.fit_score is not None and assessment.fit_score > 0.5
    assert assessment.geography_alignment is not None
    assert "channel's typical level" in assessment.explanation


def test_single_related_upload_caps_evidence_confidence() -> None:
    profile = build_owner_performance_profile(
        (
            _snapshot("fees", "sync", "2026-07-20T00:00:00Z", "US hidden bank fees", 800),
            _snapshot("rates", "sync", "2026-07-20T00:00:00Z", "Exchange rate basics", 200),
            _snapshot("budget", "sync", "2026-07-20T00:00:00Z", "Moving budget", 100),
        )
    )

    assessment = assess_owner_performance(
        TopicOpportunity(opportunity_id="fees", topic="Hidden US bank fees"),
        profile,
    )

    assert assessment.status == "applied"
    assert assessment.evidence_confidence <= 0.49


def test_owner_history_can_reorder_close_candidates_but_is_bounded() -> None:
    profile = build_owner_performance_profile(
        (
            _snapshot("fees-a", "sync", "2026-07-20T00:00:00Z", "Hidden bank fees", 1200),
            _snapshot("fees-b", "sync", "2026-07-20T00:00:00Z", "Bank charges abroad", 900),
            _snapshot("rates-a", "sync", "2026-07-20T00:00:00Z", "Exchange rate news", 50),
            _snapshot("rates-b", "sync", "2026-07-20T00:00:00Z", "Currency rate update", 40),
        )
    )
    queue = NextVideoQueue(
        channel_id="demo",
        opportunities=(
            TopicOpportunity(
                opportunity_id="rates",
                topic="Exchange rate news",
                overall_score=0.70,
                status="shortlisted",
            ),
            TopicOpportunity(
                opportunity_id="fees",
                topic="Hidden bank fees",
                overall_score=0.69,
                status="shortlisted",
            ),
        ),
    )

    updated = apply_owner_performance_to_queue(queue, profile, shortlist_size=2)

    assert updated.opportunities[0].opportunity_id == "fees"
    assert updated.metadata["owner_performance_status"] == "applied"
    assert updated.metadata["owner_performance_max_weight"] == OWNER_PERFORMANCE_MAX_WEIGHT
    for item in updated.opportunities:
        original = item.metadata["pre_owner_performance_score"]
        assert abs((item.overall_score or 0) - original) <= OWNER_PERFORMANCE_MAX_WEIGHT


def _snapshot(
    snapshot_id: str,
    sync_id: str,
    captured_at: str,
    title: str,
    views: int,
) -> VideoPerformanceSnapshot:
    return VideoPerformanceSnapshot(
        snapshot_id=snapshot_id,
        channel_id="demo",
        video_id=snapshot_id,
        title=title,
        captured_at=captured_at,
        observation_window="rolling_90_days",
        views=views,
        watch_time_hours=views / 20,
        average_percentage_viewed=min(0.85, 0.35 + views / 3000),
        subscribers_gained=max(1, views // 100),
        source_type="youtube_analytics_api",
        metadata={
            "sync_id": sync_id,
            "subscribers_lost": 0,
            "likes": views // 10,
            "comments": views // 50,
            "shares": views // 100,
        },
    )
