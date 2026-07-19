from __future__ import annotations

import json
from dataclasses import replace
from typing import Any
from pathlib import Path

import pytest
from click.testing import CliRunner

from obify.app.cli.main import cli
from obify.domain.market_catalog import MarketEvidenceCatalog, MarketScanManifest
from obify.domain.market_intelligence import MarketProfile
from obify.intelligence.market.operations.service import (
    apply_market_watchlist,
    build_market_operations_event,
    build_market_operations_status,
    cleanup_expired_market_data,
    configure_market_operations_policy,
    default_market_operations_policy,
    set_market_watch_entry,
)
from obify.intelligence.market.analysis.decision_store import current_market_decision_path
from obify.intelligence.market.analysis.evidence_store import current_market_evidence_map_path
from obify.intelligence.market.analysis.signal_store import current_market_signal_set_path
from obify.intelligence.market.operations.store import (
    load_market_operations_policy,
    write_market_operations_event,
    write_market_operations_policy,
)
from obify.intelligence.market.collection.store import MarketStoreError, market_store_paths, write_market_scan
from obify.storage import ChannelRef


NOW = "2026-07-16T12:00:00Z"


def test_operations_are_disabled_by_default_and_never_trigger_output(tmp_path: Path) -> None:
    channel = _channel(tmp_path)

    status = build_market_operations_status(channel, None, approval_path=None, as_of=NOW)

    assert status.policy_present is False
    assert status.scheduling_enabled is False
    assert status.refresh_due is True
    assert status.refresh_job.status == "disabled"
    assert status.refresh_job.scan_only is True
    assert status.production_triggered is False
    assert status.publishing_triggered is False
    assert {alert.code for alert in status.alerts} >= {
        "operations_policy_absent",
        "market_catalog_missing",
        "scheduled_refresh_disabled",
    }


def test_watchlist_is_channel_scoped_and_due_refresh_respects_budget(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    policy = configure_market_operations_policy(
        None,
        channel_id=channel.channel_id,
        scheduling_enabled=True,
        daily_search_request_budget=4,
        daily_data_request_budget=8,
    )
    policy = set_market_watch_entry(
        policy, kind="topic", value="hidden bank fees", enabled=True
    )
    policy = set_market_watch_entry(
        policy, kind="query", value="why banks charge fees", enabled=True
    )
    policy = set_market_watch_entry(
        policy, kind="channel", value="UC-reference", enabled=True
    )
    profile = MarketProfile(
        channel_id=channel.channel_id,
        niche="personal finance",
        audience="working adults",
        seed_topics=("currency gap",),
    )

    watched = apply_market_watchlist(profile, policy)
    ready = build_market_operations_status(
        channel,
        policy,
        approval_path=None,
        estimated_search_requests=4,
        estimated_data_requests=8,
        as_of=NOW,
    )
    blocked = build_market_operations_status(
        channel,
        policy,
        approval_path=None,
        estimated_search_requests=5,
        estimated_data_requests=8,
        as_of=NOW,
    )

    assert watched.seed_topics == ("currency gap", "hidden bank fees")
    assert watched.seed_queries == ("why banks charge fees",)
    assert watched.tracked_channel_ids == ("UC-reference",)
    assert ready.refresh_job.status == "ready"
    assert blocked.refresh_job.status == "blocked"


def test_expired_catalog_can_refresh_but_approval_drift_blocks(tmp_path: Path) -> None:
    catalog_channel = _channel(tmp_path / "catalog-only")
    _write_catalog(
        catalog_channel,
        generated_at="2026-07-01T00:00:00Z",
        expires_at="2026-07-10T00:00:00Z",
    )
    catalog_policy = configure_market_operations_policy(
        None, channel_id=catalog_channel.channel_id, scheduling_enabled=True
    )
    refreshable = build_market_operations_status(
        catalog_channel, catalog_policy, approval_path=None, as_of=NOW
    )

    channel = _channel(tmp_path)
    _write_catalog(
        channel,
        generated_at="2026-07-01T00:00:00Z",
        expires_at="2026-07-10T00:00:00Z",
        analysis_mode="approved_analytics",
        approval_id="approval-current",
        project_id="project-current",
        policy_version="policy-old",
    )
    approval_path = tmp_path / "approval.yaml"
    approval_path.write_text(
        """\
schema_version: 1
approval_id: approval-current
api_project_id: project-current
approved_use_case: Channel-relative public market analysis
effective_date: 2026-01-01
policy_version: policy-new
source_reference: compliance/youtube-approval.pdf
approved_metric_families:
  - market_interest
statistical_retention_days: 1095
metadata_refresh_days: 30
status: active
""",
        encoding="utf-8",
    )
    policy = configure_market_operations_policy(
        None, channel_id=channel.channel_id, scheduling_enabled=True
    )

    drifted = build_market_operations_status(
        channel, policy, approval_path=approval_path, as_of=NOW
    )
    catalog_only = build_market_operations_status(
        channel, policy, approval_path=None, as_of=NOW
    )

    assert refreshable.refresh_due is True
    assert refreshable.refresh_job.status == "ready"
    assert drifted.refresh_due is True
    assert drifted.refresh_job.status == "blocked"
    assert "policy_version_drift" in {alert.code for alert in drifted.alerts}
    assert catalog_only.refresh_job.status == "blocked"
    assert "approval_inactive_for_catalog" in {alert.code for alert in catalog_only.alerts}


def test_expiry_cleanup_previews_then_deletes_only_market_artifacts(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    scan_id = _write_catalog(
        channel,
        generated_at="2026-06-01T00:00:00Z",
        expires_at="2026-06-30T00:00:00Z",
    )
    paths = market_store_paths(channel)
    unrelated = channel.root / "videos" / "keep.txt"
    unrelated.parent.mkdir(parents=True)
    unrelated.write_text("keep", encoding="utf-8")

    preview = cleanup_expired_market_data(channel, as_of=NOW)
    applied = cleanup_expired_market_data(channel, as_of=NOW, apply=True)

    assert preview.dry_run is True
    assert preview.actions
    assert all(action.applied is False for action in preview.actions)
    assert paths.scan_dir(scan_id).exists() is False
    assert paths.current.exists() is False
    assert paths.expiry_index.exists() is False
    assert unrelated.read_text(encoding="utf-8") == "keep"
    assert applied.deleted_directories == 1
    assert applied.production_triggered is False
    assert applied.publishing_triggered is False


def test_policy_versions_and_operation_events_are_immutable(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    policy = default_market_operations_policy(channel.channel_id)
    write_market_operations_policy(channel, policy, expected_version=0)

    assert load_market_operations_policy(channel) == policy
    with pytest.raises(MarketStoreError, match="expected v0, found v1"):
        write_market_operations_policy(channel, policy, expected_version=0)

    event = build_market_operations_event(
        channel.channel_id,
        action="status_audit",
        mode="read_only",
        outcome="complete",
        occurred_at=NOW,
    )
    path = write_market_operations_event(channel, event)
    assert write_market_operations_event(channel, event) == path
    with pytest.raises(MarketStoreError, match="immutable"):
        write_market_operations_event(channel, replace(event, outcome="changed"))


def test_market_operations_cli_keeps_schedule_opt_in_and_status_machine_readable(
    tmp_path: Path,
) -> None:
    channel = _channel(tmp_path)
    runner = CliRunner()

    configured = runner.invoke(
        cli,
        [
            "--content-root",
            str(tmp_path / "content"),
            "strategy",
            "market-ops",
            "configure",
            channel.channel_id,
        ],
    )
    status = runner.invoke(
        cli,
        [
            "--content-root",
            str(tmp_path / "content"),
            "strategy",
            "market-ops",
            "status",
            channel.channel_id,
            "--as-of",
            NOW,
            "--json",
        ],
    )

    assert configured.exit_code == 0, configured.output
    assert "scheduled refresh: disabled" in configured.output
    assert status.exit_code == 0, status.output
    payload = json.loads(status.output)
    assert payload["scheduling_enabled"] is False
    assert payload["refresh_job"]["scan_only"] is True
    assert payload["production_triggered"] is False
    assert payload["publishing_triggered"] is False


class _SingleVideoApi:
    def search_videos(self, query: str, **kwargs: Any) -> dict[str, Any]:
        del query, kwargs
        return {"items": [{"id": {"videoId": "video-1"}}]}

    def list_videos(self, video_ids: tuple[str, ...]) -> dict[str, Any]:
        return {
            "items": [
                {
                    "id": video_id,
                    "snippet": {
                        "channelId": "market-channel",
                        "title": "A useful public reference",
                        "description": "Public description",
                        "publishedAt": "2026-07-10T00:00:00Z",
                        "categoryId": "27",
                    },
                    "contentDetails": {"duration": "PT8M"},
                    "statistics": {"viewCount": "1000", "likeCount": "50"},
                }
                for video_id in video_ids
            ]
        }

    def list_channels(self, channel_ids: tuple[str, ...]) -> dict[str, Any]:
        return {
            "items": [
                {
                    "id": channel_id,
                    "snippet": {
                        "title": f"Channel {channel_id}",
                        "description": "Public channel",
                        "publishedAt": "2020-01-01T00:00:00Z",
                        "country": "US",
                    },
                    "statistics": {"subscriberCount": "10000", "videoCount": "100"},
                }
                for channel_id in channel_ids
            ]
        }


def test_due_operations_run_executes_scan_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel = _channel(tmp_path)
    (channel.strategy_dir / "market-profile.yaml").write_text(
        """\
schema_version: 1
channel_id: demo
niche: practical personal finance
audience: working adults
seed_topics: [hidden fees]
objectives: [Find evidence-rich opportunities]
""",
        encoding="utf-8",
    )
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {(tmp_path / 'content').as_posix()}\n"
        "youtube:\n"
        "  public:\n"
        "    api_key: live-secret-key\n"
        "    max_pages_per_query: 1\n",
        encoding="utf-8",
    )
    policy = configure_market_operations_policy(
        None, channel_id=channel.channel_id, scheduling_enabled=True
    )
    write_market_operations_policy(channel, policy, expected_version=0)
    monkeypatch.setattr(
        "obify.app.cli.market_operations_commands.build_public_youtube_api",
        lambda api_key, num_retries: _SingleVideoApi(),
    )

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "strategy",
            "market-ops",
            "run",
            channel.channel_id,
            "--captured-at",
            NOW,
            "--json",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["scan_only"] is True
    assert payload["production_triggered"] is False
    assert payload["publishing_triggered"] is False
    assert market_store_paths(channel).current.exists()
    assert current_market_evidence_map_path(channel).exists() is False
    assert current_market_signal_set_path(channel).exists() is False
    assert current_market_decision_path(channel).exists() is False

def _channel(tmp_path: Path) -> ChannelRef:
    root = tmp_path / "content" / "channels" / "demo"
    (root / "strategy").mkdir(parents=True)
    return ChannelRef(root=root, channel_id="demo")


def _write_catalog(
    channel: ChannelRef,
    *,
    generated_at: str,
    expires_at: str,
    analysis_mode: str = "catalog",
    approval_id: str | None = None,
    project_id: str | None = None,
    policy_version: str | None = None,
) -> str:
    scan_id = "market-scan-phase28"
    manifest_path = f"cache/intelligence/public-youtube/scans/{scan_id}/manifest.json"
    catalog_path = f"cache/intelligence/public-youtube/scans/{scan_id}/catalog.json"
    manifest = MarketScanManifest(
        scan_id=scan_id,
        channel_id=channel.channel_id,
        profile_source_sha256="profile-sha",
        analysis_mode=analysis_mode,
        started_at=generated_at,
        completed_at=generated_at,
        expires_at=expires_at,
        query_ids=("query-1",),
        search_requests=2,
        data_requests=3,
        pages_fetched=1,
        video_count=0,
        channel_count=0,
        partial=False,
        warnings=(),
        raw_artifact_paths=(),
        catalog_path=catalog_path,
        youtube_derived_metrics_approval_id=approval_id,
        youtube_api_project_id=project_id,
        youtube_policy_version=policy_version,
        approved_metric_families=("market_interest",) if approval_id else (),
    )
    catalog = MarketEvidenceCatalog(
        scan_id=scan_id,
        channel_id=channel.channel_id,
        profile_source_sha256="profile-sha",
        analysis_mode=analysis_mode,
        generated_at=generated_at,
        expires_at=expires_at,
        manifest_path=manifest_path,
        catalog_path=catalog_path,
        videos=(),
        channels=(),
        query_video_ids={},
        tracked_channel_video_ids={},
        youtube_derived_metrics_approval_id=approval_id,
        youtube_api_project_id=project_id,
        youtube_policy_version=policy_version,
        approved_metric_families=("market_interest",) if approval_id else (),
    )
    write_market_scan(channel, manifest=manifest, catalog=catalog, raw_artifacts={})
    return scan_id
