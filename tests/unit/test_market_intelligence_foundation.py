from __future__ import annotations

import json
from dataclasses import asdict
from datetime import date
from pathlib import Path

import pytest
from click.testing import CliRunner

from obify.app.cli.main import cli
from obify.app.settings import SettingsError, load_settings
from obify.domain.market_intelligence import VideoOpportunityDecision
from obify.intelligence.market import (
    MarketComplianceError,
    MarketProfileError,
    build_market_research_plan,
    load_market_profile,
    require_approved_market_analysis,
    resolve_market_analysis_access,
)
from obify.storage import ChannelRef


def test_market_profile_loads_and_builds_deterministic_zero_network_plan(
    tmp_path: Path,
) -> None:
    channel = _channel(tmp_path)
    _write_profile(
        channel,
        """\
schema_version: 1
channel_id: demo
niche: practical personal finance
audience: working adults trying to stop losing money
language: en
regions: [US, GB]
formats: [long_form]
horizon_days: 120
seed_topics:
  - hidden subscription costs
seed_queries:
  - why small fees keep people poor
exclusions:
  - individual financial advice
own_channel_id: UC1234567890123456789012
tracked_channel_ids:
  - UC-reference
objectives:
  - Find urgent, evidence-rich money problems
max_queries: 10
""",
    )

    loaded = load_market_profile(channel)

    assert loaded is not None
    assert loaded.profile.niche == "practical personal finance"
    assert loaded.profile.regions == ("US", "GB")
    assert loaded.profile.own_channel_id == "UC1234567890123456789012"
    access = resolve_market_analysis_access(None)
    first = build_market_research_plan(
        loaded.profile,
        profile_source_path=loaded.source_path,
        profile_source_sha256=loaded.source_sha256,
        access=access,
        public_api_key_configured=False,
        public_record_ttl_days=30,
        search_request_limit=100,
        max_results_per_query=25,
    )
    second = build_market_research_plan(
        loaded.profile,
        profile_source_path=loaded.source_path,
        profile_source_sha256=loaded.source_sha256,
        access=access,
        public_api_key_configured=False,
        public_record_ttl_days=30,
        search_request_limit=100,
        max_results_per_query=25,
    )

    assert first == second
    assert len(first.queries) == 4
    assert first.quota.search_requests == 4
    assert first.quota.tracked_channel_requests == 4
    assert first.analysis_mode == "catalog"
    assert first.live_requests_enabled is False
    assert {query.region for query in first.queries} == {"US", "GB"}
    assert any("forbids" in warning for warning in first.warnings)


def test_market_profile_rejects_wrong_channel_and_missing_seeds(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    _write_profile(
        channel,
        """\
schema_version: 1
channel_id: another-channel
niche: personal finance
audience: working adults
""",
    )

    with pytest.raises(MarketProfileError, match="does not match"):
        load_market_profile(channel)


def test_decision_contract_enforces_winner_alternatives_and_human_selection() -> None:
    with pytest.raises(ValueError, match="winner_bundle_id"):
        VideoOpportunityDecision(
            decision_id="decision-1",
            channel_id="demo",
            status="recommended",
            winner_bundle_id=None,
            alternative_bundle_ids=("bundle-2", "bundle-3"),
            rationale="Evidence supports a clear winner.",
            confidence=0.8,
            unknowns=(),
            generated_at="2026-07-15T00:00:00Z",
            expires_at="2026-08-14T00:00:00Z",
            analysis_version="1",
        )

    decision = VideoOpportunityDecision(
        decision_id="decision-2",
        channel_id="demo",
        status="insufficient_evidence",
        winner_bundle_id=None,
        alternative_bundle_ids=(),
        rationale="The evidence is too concentrated.",
        confidence=0.2,
        unknowns=("Cross-channel demand",),
        generated_at="2026-07-15T00:00:00Z",
        expires_at="2026-08-14T00:00:00Z",
        analysis_version="1",
    )

    assert decision.creator_selection_required is True


def test_compliance_gate_defaults_to_catalog_and_requires_exact_metric_family(
    tmp_path: Path,
) -> None:
    catalog = resolve_market_analysis_access(None)
    assert catalog.mode == "catalog"
    with pytest.raises(MarketComplianceError, match="unavailable in catalog mode"):
        require_approved_market_analysis(catalog, metric_family="market_interest")

    approval_path = tmp_path / "approval.yaml"
    approval_path.write_text(
        """\
schema_version: 1
approval_id: youtube-approval-2026
api_project_id: obify-market-project
approved_use_case: Channel-relative public market analysis
effective_date: 2026-01-01
policy_version: youtube-derived-metrics-2026-01
source_reference: compliance/youtube-approval.pdf
approved_metric_families:
  - market_interest
  - saturation
statistical_retention_days: 1095
metadata_refresh_days: 30
status: active
""",
        encoding="utf-8",
    )
    approved = resolve_market_analysis_access(approval_path, as_of=date(2026, 7, 15))

    assert approved.mode == "approved_analytics"
    assert (
        require_approved_market_analysis(approved, metric_family="market_interest").approval_id
        == "youtube-approval-2026"
    )
    with pytest.raises(MarketComplianceError, match="does not permit"):
        require_approved_market_analysis(approved, metric_family="audience_demographics")


def test_public_youtube_settings_are_global_bounded_and_environment_overridable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    approval_path = tmp_path / "approval.yaml"
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        "youtube:\n"
        "  public:\n"
        "    api_key: yaml-secret\n"
        "    search_request_limit: 40\n"
        "    record_ttl_days: 21\n"
        "    max_results_per_query: 20\n"
        f"    approval_path: {approval_path.as_posix()}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("OBIFY_YOUTUBE_PUBLIC_API_KEY", "environment-secret")

    settings = load_settings(settings_path)

    assert settings.youtube.public.api_key == "environment-secret"
    assert settings.youtube.public.search_request_limit == 40
    assert settings.youtube.public.record_ttl_days == 21
    assert settings.youtube.public.max_results_per_query == 20
    assert settings.youtube.public.approval_path == approval_path
    assert "environment-secret" not in repr(settings.youtube.public)

    settings_path.write_text("youtube:\n  public:\n    record_ttl_days: 31\n", encoding="utf-8")
    with pytest.raises(SettingsError, match="must not exceed 30"):
        load_settings(settings_path)


def test_discover_market_cli_is_dry_run_only_and_does_not_expose_api_key(
    tmp_path: Path,
) -> None:
    channel = _channel(tmp_path)
    _write_profile(
        channel,
        """\
schema_version: 1
channel_id: demo
niche: practical personal finance
audience: working adults
seed_topics: [hidden fees]
objectives: [Find a timely educational opportunity]
""",
    )
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {channel.root.parents[1].as_posix()}\n"
        "youtube:\n"
        "  public:\n"
        "    api_key: never-print-this-key\n",
        encoding="utf-8",
    )
    no_key_settings_path = tmp_path / "settings-no-key.yaml"
    no_key_settings_path.write_text(
        f"content_root: {channel.root.parents[1].as_posix()}\n", encoding="utf-8"
    )
    runner = CliRunner()

    blocked = runner.invoke(
        cli,
        ["--settings", str(no_key_settings_path), "discover", "market", "demo"],
    )
    result = runner.invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "discover",
            "market",
            "demo",
            "--dry-run",
            "--json",
        ],
    )

    assert blocked.exit_code != 0
    assert "youtube.public.api_key" in blocked.output
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["channel_id"] == "demo"
    assert payload["analysis_mode"] == "catalog"
    assert payload["live_requests_enabled"] is False
    assert payload["public_api_key_configured"] is True
    assert "never-print-this-key" not in result.output
    assert asdict(resolve_market_analysis_access(None))["mode"] == "catalog"


def _channel(tmp_path: Path) -> ChannelRef:
    root = tmp_path / "content" / "channels" / "demo"
    (root / "strategy").mkdir(parents=True)
    return ChannelRef(root=root, channel_id="demo")


def _write_profile(channel: ChannelRef, content: str) -> None:
    (channel.strategy_dir / "market-profile.yaml").write_text(content, encoding="utf-8")
