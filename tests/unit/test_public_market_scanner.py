from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from click.testing import CliRunner

from obify.app.cli.main import cli
from obify.domain.market_intelligence import MarketAnalysisAccess, MarketProfile
from obify.intelligence.market.collection.query_plan import build_market_research_plan
from obify.intelligence.market.collection.scan import MarketScanOptions, scan_public_youtube_market
from obify.intelligence.youtube.public.api import GooglePublicYouTubeDataApi
from obify.storage import ChannelRef


class FakePublicYouTubeApi:
    def __init__(self) -> None:
        self.search_calls: list[dict[str, Any]] = []
        self.video_calls: list[tuple[str, ...]] = []
        self.channel_calls: list[tuple[str, ...]] = []
        self.playlist_calls: list[dict[str, Any]] = []

    def search_videos(self, query: str, **kwargs: Any) -> dict[str, Any]:
        self.search_calls.append({"query": query, **kwargs})
        if kwargs.get("page_token") is None:
            return {
                "items": [{"id": {"videoId": "video-1"}}],
                "nextPageToken": "page-2",
            }
        return {"items": [{"id": {"videoId": "video-2"}}]}

    def list_videos(self, video_ids: tuple[str, ...]) -> dict[str, Any]:
        self.video_calls.append(video_ids)
        items = []
        for video_id in video_ids:
            channel_id = "tracked-channel" if video_id == "video-3" else "market-channel"
            items.append(_video_item(video_id, channel_id=channel_id))
        return {"items": items}

    def list_channels(self, channel_ids: tuple[str, ...]) -> dict[str, Any]:
        self.channel_calls.append(channel_ids)
        return {"items": [_channel_item(channel_id) for channel_id in channel_ids]}

    def list_playlist_items(
        self,
        playlist_id: str,
        *,
        max_results: int,
        page_token: str | None = None,
    ) -> dict[str, Any]:
        self.playlist_calls.append(
            {
                "playlist_id": playlist_id,
                "max_results": max_results,
                "page_token": page_token,
            }
        )
        return {"items": [{"contentDetails": {"videoId": "video-3"}}]}


class PartiallyFailingApi(FakePublicYouTubeApi):
    def search_videos(self, query: str, **kwargs: Any) -> dict[str, Any]:
        if query == "broken query":
            from obify.intelligence.youtube.public.api import PublicYouTubeApiError

            raise PublicYouTubeApiError("simulated search failure")
        return super().search_videos(query, **kwargs)


def test_market_scanner_paginates_enriches_tracks_uploads_and_reuses_fresh_catalog(
    tmp_path: Path,
) -> None:
    channel = _channel(tmp_path)
    profile = _profile(own_channel_id="tracked-channel")
    plan = _plan(profile, profile_hash="profile-hash")
    api = FakePublicYouTubeApi()
    progress: list[tuple[int, int]] = []
    enrichment: list[tuple[str, int]] = []
    options = MarketScanOptions(
        captured_at="2026-07-15T12:00:00Z",
        record_ttl_days=30,
        max_results_per_page=25,
        max_pages_per_query=2,
        search_request_limit=10,
        data_request_limit=20,
        query_progress=lambda current, total: progress.append((current, total)),
        enrichment_progress=lambda kind, count: enrichment.append((kind, count)),
    )

    first = scan_public_youtube_market(
        channel,
        plan=plan,
        tracked_channel_ids=profile.tracked_channel_ids,
        own_channel_id=profile.own_channel_id,
        api=api,
        options=options,
    )
    calls_after_first = (
        len(api.search_calls),
        len(api.video_calls),
        len(api.channel_calls),
        len(api.playlist_calls),
    )
    second = scan_public_youtube_market(
        channel,
        plan=plan,
        tracked_channel_ids=profile.tracked_channel_ids,
        own_channel_id=profile.own_channel_id,
        api=api,
        options=options,
    )

    assert first.reused is False
    assert first.manifest is not None
    assert first.manifest.partial is False
    assert first.manifest.search_requests == 2
    assert first.manifest.data_requests == 4
    assert first.catalog.contains_derived_market_metrics is False
    assert {video.video_id for video in first.catalog.videos} == {
        "video-1",
        "video-2",
        "video-3",
    }
    assert {item.channel_id for item in first.catalog.channels} == {
        "market-channel",
        "tracked-channel",
    }
    assert first.catalog.tracked_channel_video_ids == {"tracked-channel": ("video-3",)}
    assert first.catalog.own_channel_id == "tracked-channel"
    assert first.catalog.expires_at == "2026-08-14T12:00:00Z"
    assert first.catalog_path.exists()
    assert first.manifest_path.exists()
    assert (first.catalog_path.parent / "search-pages").is_dir()
    assert (channel.root / "cache" / "intelligence" / "public-youtube" / "current.json").exists()

    assert second.reused is True
    assert second.manifest is None
    assert second.quota.search_requests == 0
    assert calls_after_first == (
        len(api.search_calls),
        len(api.video_calls),
        len(api.channel_calls),
        len(api.playlist_calls),
    )
    assert progress == [(1, 1)]
    assert enrichment == [("videos", 3), ("channels", 1)]


def test_market_scanner_preserves_usable_evidence_after_partial_search_failure(
    tmp_path: Path,
) -> None:
    channel = _channel(tmp_path)
    profile = _profile(seed_topics=("working query", "broken query"))
    plan = _plan(profile, profile_hash="partial-profile")
    progress: list[tuple[int, int]] = []
    enrichment: list[tuple[str, int]] = []

    result = scan_public_youtube_market(
        channel,
        plan=plan,
        tracked_channel_ids=(),
        api=PartiallyFailingApi(),
        options=MarketScanOptions(
            captured_at="2026-07-15T12:00:00Z",
            max_pages_per_query=1,
            query_progress=lambda current, total: progress.append((current, total)),
            enrichment_progress=lambda kind, count: enrichment.append((kind, count)),
        ),
    )

    assert result.manifest is not None
    assert result.manifest.partial is True
    assert {video.video_id for video in result.catalog.videos} == {"video-1"}
    assert any("simulated search failure" in warning for warning in result.manifest.warnings)
    saved = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    assert saved["partial"] is True
    assert saved["video_count"] == 1
    assert progress == [(1, 2), (2, 2)]
    assert enrichment == [("videos", 1), ("channels", 1)]


def test_google_public_adapter_applies_public_search_dimensions() -> None:
    service = RecordingService()
    api = GooglePublicYouTubeDataApi(service, num_retries=4)

    payload = api.search_videos(
        "hidden fees",
        published_after="2026-04-01T00:00:00Z",
        max_results=25,
        page_token="next",
        region_code="US",
        relevance_language="en",
        content_format="shorts",
    )

    assert payload == {"items": []}
    assert service.last_parameters == {
        "part": "snippet",
        "q": "hidden fees",
        "type": "video",
        "order": "relevance",
        "publishedAfter": "2026-04-01T00:00:00Z",
        "maxResults": 25,
        "pageToken": "next",
        "regionCode": "US",
        "relevanceLanguage": "en",
        "videoDuration": "short",
    }
    assert service.request.retries == 4


def test_live_market_cli_writes_catalog_without_printing_key(tmp_path: Path, monkeypatch) -> None:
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
        f"content_root: {channel.root.parents[1].as_posix()}\n"
        "youtube:\n"
        "  public:\n"
        "    api_key: live-secret-key\n"
        "    max_pages_per_query: 1\n",
        encoding="utf-8",
    )
    fake = FakePublicYouTubeApi()
    monkeypatch.setattr(
        "obify.app.cli.market_commands.build_public_youtube_api",
        lambda api_key, num_retries: fake,
    )

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "discover",
            "market",
            "demo",
            "--captured-at",
            "2026-07-15T12:00:00Z",
            "--json",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["reused"] is False
    assert payload["catalog"]["contains_derived_market_metrics"] is False
    assert payload["catalog"]["videos"][0]["video_id"] == "video-1"
    assert "live-secret-key" not in result.output


class RecordingRequest:
    def __init__(self) -> None:
        self.retries: int | None = None

    def execute(self, *, num_retries: int) -> dict[str, Any]:
        self.retries = num_retries
        return {"items": []}


class RecordingResource:
    def __init__(self, service: "RecordingService") -> None:
        self.service = service

    def list(self, **parameters: Any) -> RecordingRequest:
        self.service.last_parameters = parameters
        return self.service.request


class RecordingService:
    def __init__(self) -> None:
        self.request = RecordingRequest()
        self.last_parameters: dict[str, Any] = {}

    def search(self) -> RecordingResource:
        return RecordingResource(self)


def _channel(tmp_path: Path) -> ChannelRef:
    root = tmp_path / "content" / "channels" / "demo"
    (root / "strategy").mkdir(parents=True)
    return ChannelRef(root=root, channel_id="demo")


def _profile(
    *,
    seed_topics: tuple[str, ...] = ("hidden fees",),
    tracked_channel_ids: tuple[str, ...] = (),
    own_channel_id: str | None = None,
) -> MarketProfile:
    return MarketProfile(
        channel_id="demo",
        niche="practical personal finance",
        audience="working adults",
        seed_topics=seed_topics,
        own_channel_id=own_channel_id,
        tracked_channel_ids=tracked_channel_ids,
        objectives=("Find evidence-rich opportunities",),
    )


def _plan(profile: MarketProfile, *, profile_hash: str):
    return build_market_research_plan(
        profile,
        profile_source_path="strategy/market-profile.yaml",
        profile_source_sha256=profile_hash,
        access=MarketAnalysisAccess(mode="catalog", reason="test catalog mode"),
        public_api_key_configured=True,
        public_record_ttl_days=30,
        search_request_limit=100,
        data_request_limit=1_000,
        max_results_per_query=25,
        max_pages_per_query=2,
    )


def _video_item(video_id: str, *, channel_id: str) -> dict[str, Any]:
    return {
        "id": video_id,
        "snippet": {
            "channelId": channel_id,
            "title": f"Title for {video_id}",
            "description": f"Description for {video_id}",
            "publishedAt": "2026-07-10T00:00:00Z",
            "categoryId": "27",
        },
        "contentDetails": {"duration": "PT8M"},
        "statistics": {"viewCount": "1000", "likeCount": "50"},
    }


def _channel_item(channel_id: str) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": channel_id,
        "snippet": {
            "title": f"Channel {channel_id}",
            "description": "Public channel description",
            "publishedAt": "2020-01-01T00:00:00Z",
            "country": "US",
        },
        "statistics": {"subscriberCount": "10000", "videoCount": "100"},
    }
    if channel_id == "tracked-channel":
        item["contentDetails"] = {"relatedPlaylists": {"uploads": "uploads-playlist"}}
    return item
