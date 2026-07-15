from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from obify.app.cli.main import cli
from obify.app.settings import load_settings
from obify.intelligence import youtube_oauth
from obify.intelligence.youtube_api import GoogleYouTubeDataApi
from obify.intelligence.youtube_oauth import (
    YOUTUBE_SCOPES,
    YouTubeOAuthError,
    connect_youtube_channel,
    disconnect_youtube_channel,
    youtube_connection_status,
)
from obify.intelligence.youtube_sync import (
    YouTubeQuotaExceeded,
    YouTubeSyncOptions,
    sync_youtube_channel,
)
from obify.storage import ChannelRef


class MemoryCredentialStore:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def get(self, channel_id: str) -> str | None:
        return self.values.get(channel_id)

    def set(self, channel_id: str, credential_json: str) -> None:
        self.values[channel_id] = credential_json

    def delete(self, channel_id: str) -> None:
        self.values.pop(channel_id, None)


class FakeDataApi:
    def __init__(self) -> None:
        self.upload_tokens: list[str | None] = []

    def get_my_channel(self) -> dict[str, Any]:
        return {
            "items": [
                {
                    "id": "UC-remote",
                    "contentDetails": {"relatedPlaylists": {"uploads": "UU-uploads"}},
                }
            ]
        }

    def list_uploads(self, playlist_id: str, *, page_token: str | None = None) -> dict[str, Any]:
        assert playlist_id == "UU-uploads"
        self.upload_tokens.append(page_token)
        if page_token is None:
            return {
                "nextPageToken": "page-2",
                "items": [
                    {
                        "contentDetails": {
                            "videoId": "video-a",
                            "videoPublishedAt": "2026-07-14T10:00:00Z",
                        }
                    }
                ],
            }
        assert page_token == "page-2"
        return {
            "items": [
                {
                    "contentDetails": {
                        "videoId": "video-b",
                        "videoPublishedAt": "2026-07-13T10:00:00Z",
                    }
                }
            ]
        }

    def list_videos(self, video_ids: tuple[str, ...]) -> dict[str, Any]:
        return {
            "items": [
                {
                    "id": video_id,
                    "snippet": {
                        "title": f"Title {video_id}",
                        "publishedAt": f"2026-07-{14 if video_id == 'video-a' else 13}T10:00:00Z",
                    },
                    "contentDetails": {"duration": "PT6M"},
                }
                for video_id in video_ids
            ]
        }


class FakeAnalyticsApi:
    def query_video_metrics(self, **_: Any) -> dict[str, Any]:
        headers = [
            "video",
            "views",
            "estimatedMinutesWatched",
            "averageViewDuration",
            "averageViewPercentage",
            "subscribersGained",
            "subscribersLost",
        ]
        return {
            "columnHeaders": [{"name": name} for name in headers],
            "rows": [
                ["video-a", 1000, 2500, 150, 41.7, 20, 2],
                ["video-b", 500, 1000, 120, 33.3, 8, 1],
            ],
        }

    def query_traffic_sources(self, video_ids: tuple[str, ...], **_: Any) -> dict[str, Any]:
        headers = ["video", "insightTrafficSourceType", "views", "estimatedMinutesWatched"]
        rows = []
        for video_id in video_ids:
            rows.extend(
                [
                    [video_id, "YT_SEARCH", 60, 100],
                    [video_id, "RELATED_VIDEO", 40, 80],
                ]
            )
        return {
            "columnHeaders": [{"name": name} for name in headers],
            "rows": rows,
        }


def test_oauth_credentials_are_external_and_errors_do_not_echo_secrets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client_file = tmp_path / "client.json"
    client_file.write_text("{}", encoding="utf-8")
    store = MemoryCredentialStore()

    class Credentials:
        scopes = YOUTUBE_SCOPES

        @staticmethod
        def to_json() -> str:
            return json.dumps(
                {
                    "refresh_token": "stored-secret",
                    "client_id": "client-id",
                    "client_secret": "client-secret",
                    "scopes": list(YOUTUBE_SCOPES),
                }
            )

    class Flow:
        @classmethod
        def from_client_secrets_file(cls, *_: Any, **__: Any) -> Flow:
            return cls()

        def run_local_server(self, **_: Any) -> Credentials:
            return Credentials()

    monkeypatch.setattr(youtube_oauth, "_installed_app_flow", lambda: Flow)
    connected = connect_youtube_channel("demo", client_file, store=store)

    assert connected.connected is True
    assert "stored-secret" in store.values["demo"]
    assert not tuple(tmp_path.rglob("*credentials*"))
    assert youtube_connection_status("demo", store=store).connected is True
    assert disconnect_youtube_channel("demo", store=store).connected is False
    assert youtube_connection_status("demo", store=store).connected is False

    class FailingFlow(Flow):
        def run_local_server(self, **_: Any) -> Credentials:
            raise RuntimeError("refresh_token=must-not-leak")

    monkeypatch.setattr(youtube_oauth, "_installed_app_flow", lambda: FailingFlow)
    with pytest.raises(YouTubeOAuthError) as error:
        connect_youtube_channel("demo", client_file, store=store)
    assert "must-not-leak" not in str(error.value)


def test_sync_normalizes_api_evidence_and_is_idempotent(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    data = FakeDataApi()
    analytics = FakeAnalyticsApi()
    options = YouTubeSyncOptions(
        start_date="2026-07-01",
        end_date="2026-07-14",
        captured_at="2026-07-15T08:00:00Z",
    )

    first = sync_youtube_channel(channel, data_api=data, analytics_api=analytics, options=options)
    second = sync_youtube_channel(
        channel,
        data_api=data,
        analytics_api=analytics,
        options=YouTubeSyncOptions(
            start_date=options.start_date,
            end_date=options.end_date,
            captured_at="2026-07-15T09:00:00Z",
        ),
    )

    assert first.sync_id == second.sync_id
    assert first.new_snapshot_count == 2
    assert second.new_snapshot_count == 0
    assert first.discovered_video_count == 2
    assert first.quota.data_api_units == 4
    assert first.quota.analytics_requests == 2
    assert second.quota.data_api_units == 8
    snapshot = first.snapshots[0]
    assert snapshot.views == 1000
    assert snapshot.watch_time_hours == pytest.approx(2500 / 60)
    assert snapshot.average_percentage_viewed == pytest.approx(0.417)
    assert snapshot.impressions is None
    assert snapshot.impressions_ctr is None
    assert snapshot.completeness == "partial"
    assert snapshot.traffic_sources == {"RELATED_VIDEO": 0.4, "YT_SEARCH": 0.6}
    assert first.raw_artifact_path.exists()
    assert first.sync_state_path.exists()
    assert len(tuple(channel.analytics_snapshots_dir.rglob("*.json"))) == 2
    state = json.loads(first.sync_state_path.read_text(encoding="utf-8"))
    assert state["youtube_channel_id"] == "UC-remote"
    assert state["known_video_ids"] == ["video-a", "video-b"]


def test_sync_stops_before_exceeding_local_data_api_budget(tmp_path: Path) -> None:
    channel = _channel(tmp_path)

    with pytest.raises(YouTubeQuotaExceeded):
        sync_youtube_channel(
            channel,
            data_api=FakeDataApi(),
            analytics_api=FakeAnalyticsApi(),
            options=YouTubeSyncOptions(
                start_date="2026-07-01",
                end_date="2026-07-14",
                captured_at="2026-07-15T08:00:00Z",
                quota_limit=1,
            ),
        )

    ledger = json.loads(
        (channel.analytics_api_quota_dir / "2026-07-15.json").read_text(encoding="utf-8")
    )
    assert ledger["data_api_units"] == 1
    assert not channel.youtube_sync_state_path.exists()


def test_google_adapter_passes_retry_count_and_rejects_unsafe_batches() -> None:
    class Request:
        def __init__(self) -> None:
            self.retries: int | None = None

        def execute(self, *, num_retries: int) -> dict[str, Any]:
            self.retries = num_retries
            return {"items": []}

    request = Request()

    class Videos:
        def list(self, **parameters: Any) -> Request:
            assert parameters["id"] == "a,b"
            return request

    class Service:
        @staticmethod
        def videos() -> Videos:
            return Videos()

    api = GoogleYouTubeDataApi(Service(), num_retries=4)
    assert api.list_videos(("a", "b")) == {"items": []}
    assert request.retries == 4
    with pytest.raises(Exception, match="between 1 and 50"):
        api.list_videos(())


def test_youtube_settings_are_non_secret_and_optional(tmp_path: Path) -> None:
    path = tmp_path / "settings.yaml"
    path.write_text(
        "youtube:\n"
        "  quota_limit: 250\n"
        "  max_retries: 5\n"
        "  lookback_days: 14\n"
        "  include_traffic_sources: false\n",
        encoding="utf-8",
    )

    settings = load_settings(path)

    assert settings.youtube.quota_limit == 250
    assert settings.youtube.max_retries == 5
    assert settings.youtube.lookback_days == 14
    assert settings.youtube.include_traffic_sources is False
    assert "token" not in settings.youtube.__dict__
    assert "secret" not in settings.youtube.__dict__


def test_youtube_cli_exposes_optional_sync_and_validates_dates(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    runner = CliRunner()
    content_root = channel.root.parents[1]

    help_result = runner.invoke(cli, ["youtube", "--help"])
    invalid = runner.invoke(
        cli,
        [
            "--content-root",
            str(content_root),
            "youtube",
            "sync",
            "demo",
            "--start-date",
            "not-a-date",
        ],
    )

    assert help_result.exit_code == 0, help_result.output
    assert all(name in help_result.output for name in ("connect", "status", "disconnect", "sync"))
    assert invalid.exit_code != 0
    assert "dates must use YYYY-MM-DD" in invalid.output


def _channel(tmp_path: Path) -> ChannelRef:
    root = tmp_path / "content" / "channels" / "demo"
    root.mkdir(parents=True)
    return ChannelRef(root=root, channel_id="demo")
