from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

from obify.domain.market_intelligence import (
    DerivedMetricsApproval,
    MarketAnalysisAccess,
    MarketProfile,
)
from obify.intelligence.market.collection.query_plan import build_market_research_plan
from obify.intelligence.market.collection.scan import (
    MarketScanOptions,
    scan_public_youtube_market,
)
from obify.storage import ChannelRef


class ApprovalAwareFakeApi:
    def __init__(self) -> None:
        self.search_calls = 0

    def search_videos(self, query: str, **kwargs: Any) -> dict[str, Any]:
        self.search_calls += 1
        return {"items": [{"id": {"videoId": "video-1"}}]}

    def list_videos(self, video_ids: tuple[str, ...]) -> dict[str, Any]:
        return {
            "items": [
                {
                    "id": "video-1",
                    "snippet": {
                        "channelId": "market-channel",
                        "title": "Hidden fee pressure",
                        "description": "A public finance explanation.",
                        "publishedAt": "2026-07-10T00:00:00Z",
                        "categoryId": "27",
                    },
                    "contentDetails": {"duration": "PT8M"},
                    "statistics": {"viewCount": "1000"},
                }
            ]
        }

    def list_channels(self, channel_ids: tuple[str, ...]) -> dict[str, Any]:
        return {
            "items": [
                {
                    "id": "market-channel",
                    "snippet": {
                        "title": "Market Channel",
                        "description": "Public channel.",
                        "publishedAt": "2020-01-01T00:00:00Z",
                    },
                    "statistics": {"subscriberCount": "1000"},
                }
            ]
        }

    def list_playlist_items(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        raise AssertionError("No tracked-channel playlist request was expected.")


def test_scanner_reuses_only_catalogs_with_matching_approval_and_api_project(
    tmp_path: Path,
) -> None:
    root = tmp_path / "content" / "channels" / "demo"
    root.mkdir(parents=True)
    channel = ChannelRef(root=root, channel_id="demo")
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
        metadata_refresh_days=30,
    )
    first_plan = _plan(profile, approval)
    api = ApprovalAwareFakeApi()
    options = MarketScanOptions(
        captured_at="2026-07-15T12:00:00Z",
        max_pages_per_query=1,
    )

    first = scan_public_youtube_market(
        channel,
        plan=first_plan,
        tracked_channel_ids=(),
        api=api,
        options=options,
    )
    reused = scan_public_youtube_market(
        channel,
        plan=first_plan,
        tracked_channel_ids=(),
        api=api,
        options=options,
    )
    changed_plan = _plan(
        profile,
        replace(approval, approval_id="approval-2", api_project_id="api-project-2"),
    )
    changed = scan_public_youtube_market(
        channel,
        plan=changed_plan,
        tracked_channel_ids=(),
        api=api,
        options=options,
    )

    assert first.reused is False
    assert first.catalog.youtube_derived_metrics_approval_id == "approval-1"
    assert first.catalog.youtube_api_project_id == "api-project-1"
    assert first.manifest is not None
    assert first.manifest.approved_metric_families == ("market_interest",)
    assert reused.reused is True
    assert changed.reused is False
    assert changed.catalog.youtube_derived_metrics_approval_id == "approval-2"
    assert changed.catalog.youtube_api_project_id == "api-project-2"
    assert changed.catalog.scan_id != first.catalog.scan_id
    assert api.search_calls == 2


def _plan(profile: MarketProfile, approval: DerivedMetricsApproval):
    return build_market_research_plan(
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
        data_request_limit=1_000,
        max_results_per_query=25,
        max_pages_per_query=1,
    )
