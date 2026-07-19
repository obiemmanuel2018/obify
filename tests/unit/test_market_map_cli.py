from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from click.testing import CliRunner

from obify.app.cli.main import cli
from obify.domain.market_catalog import MarketEvidenceCatalog
from obify.domain.market_intelligence import (
    MarketAnalysisAccess,
    PublicEvidenceLifecycle,
    PublicVideoRecord,
)
from obify.intelligence.market.collection.profile import load_market_profile
from obify.intelligence.market.collection.query_plan import build_market_research_plan
from obify.intelligence.market.collection.store import market_store_paths
from obify.storage import ChannelRef


def test_market_map_cli_builds_evidence_without_network_or_overwriting_discovery(
    tmp_path: Path,
) -> None:
    channel = _channel(tmp_path)
    profile_path = channel.strategy_dir / "market-profile.yaml"
    profile_path.write_text(
        """\
schema_version: 1
channel_id: demo
niche: practical personal finance
audience: working adults
formats: [long_form, shorts]
seed_topics: [hidden bank fees]
objectives: [Find source-rich editorial territory]
""",
        encoding="utf-8",
    )
    loaded = load_market_profile(channel)
    assert loaded is not None
    plan = build_market_research_plan(
        loaded.profile,
        profile_source_path=loaded.source_path,
        profile_source_sha256=loaded.source_sha256,
        access=MarketAnalysisAccess(mode="catalog", reason="test catalog mode"),
        public_api_key_configured=False,
        public_record_ttl_days=30,
        search_request_limit=100,
        data_request_limit=1_000,
        max_results_per_query=25,
        max_pages_per_query=1,
    )
    query_by_format = {query.content_format: query.query_id for query in plan.queries}
    catalog = MarketEvidenceCatalog(
        scan_id="market-scan-cli1234",
        channel_id="demo",
        profile_source_sha256=loaded.source_sha256,
        analysis_mode="catalog",
        generated_at="2026-07-15T12:00:00Z",
        expires_at="2026-08-14T12:00:00Z",
        manifest_path="cache/intelligence/public-youtube/scans/market-scan-cli1234/manifest.json",
        catalog_path="cache/intelligence/public-youtube/scans/market-scan-cli1234/catalog.json",
        videos=(
            _video("video-1", "Hidden bank fees explained", "PT8M"),
            _video("video-2", "Hidden bank fees cost families", "PT50S"),
        ),
        channels=(),
        query_video_ids={
            query_by_format["long_form"]: ("video-1",),
            query_by_format["shorts"]: ("video-2",),
        },
        tracked_channel_video_ids={},
    )
    current = market_store_paths(channel).current
    current.parent.mkdir(parents=True)
    current.write_text(json.dumps(asdict(catalog)), encoding="utf-8")
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {channel.root.parents[1].as_posix()}\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "discover",
            "market-map",
            "demo",
            "--generated-at",
            "2026-07-15T13:00:00Z",
            "--export-discovery",
            "--json",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["evidence_map"]["contains_derived_market_metrics"] is False
    assert payload["evidence_map"]["clusters"]
    assert Path(payload["evidence_map_path"]).exists()
    assert Path(payload["discovery_path"]).exists()
    assert not (channel.root / "cache" / "discovery" / "ideas.json").exists()


def test_market_map_cli_requires_a_fresh_matching_catalog(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    (channel.strategy_dir / "market-profile.yaml").write_text(
        """\
schema_version: 1
channel_id: demo
niche: practical personal finance
audience: working adults
seed_topics: [hidden fees]
""",
        encoding="utf-8",
    )
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        f"content_root: {channel.root.parents[1].as_posix()}\n",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        ["--settings", str(settings_path), "discover", "market-map", "demo"],
    )

    assert result.exit_code != 0
    assert "obify discover market demo" in result.output


def _channel(tmp_path: Path) -> ChannelRef:
    root = tmp_path / "content" / "channels" / "demo"
    (root / "strategy").mkdir(parents=True)
    return ChannelRef(root=root, channel_id="demo")


def _video(video_id: str, title: str, duration: str) -> PublicVideoRecord:
    lifecycle = PublicEvidenceLifecycle(
        retrieved_at="2026-07-15T12:00:00Z",
        refresh_by="2026-08-14T12:00:00Z",
        delete_by="2026-08-14T12:00:00Z",
    )
    return PublicVideoRecord(
        record_id=f"youtube-video-{video_id}",
        video_id=video_id,
        channel_id="market-channel",
        title=title,
        description="These fees quietly drain your paycheck.",
        published_at="2026-07-10T00:00:00Z",
        duration=duration,
        category_id="27",
        statistics={"viewCount": 100},
        source_url=f"https://www.youtube.com/watch?v={video_id}",
        lifecycle=lifecycle,
    )
