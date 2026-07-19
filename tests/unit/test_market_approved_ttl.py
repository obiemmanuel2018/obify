from __future__ import annotations

from obify.domain.market_intelligence import (
    DerivedMetricsApproval,
    MarketAnalysisAccess,
    MarketProfile,
)
from obify.intelligence.market.collection.query_plan import build_market_research_plan


def test_approved_scan_uses_stricter_metadata_refresh_limit() -> None:
    profile = MarketProfile(
        channel_id="demo",
        niche="practical personal finance",
        audience="working adults",
        seed_topics=("hidden fees",),
    )
    approval = DerivedMetricsApproval(
        approval_id="approval-1",
        api_project_id="api-project-1",
        approved_use_case="Approved market analytics",
        effective_date="2026-06-01",
        policy_version="youtube-derived-metrics-2026-06",
        source_reference="compliance/approval.pdf",
        approved_metric_families=("market_interest",),
        statistical_retention_days=1_095,
        metadata_refresh_days=7,
    )

    plan = build_market_research_plan(
        profile,
        profile_source_path="strategy/market-profile.yaml",
        profile_source_sha256="profile-hash",
        access=MarketAnalysisAccess(
            mode="approved_analytics",
            reason="Active approval",
            approval=approval,
        ),
        public_api_key_configured=True,
        public_record_ttl_days=30,
        search_request_limit=100,
        max_results_per_query=25,
    )

    assert plan.public_record_ttl_days == 7
    assert any("reduced" in warning for warning in plan.warnings)
