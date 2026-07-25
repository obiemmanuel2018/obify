from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from click.testing import CliRunner

from obify.app.cli import intelligence_commands
from obify.app.cli.main import cli
from obify.app.settings import load_settings
from obify.intelligence.channel.performance import load_performance_snapshots
from obify.intelligence.youtube.owner import (
    GOOGLE_OWNER_SCOPES,
    GoogleOwnerAnalyticsApi,
    OwnerAnalyticsApiError,
    OwnerAnalyticsSyncError,
    OwnerAnalyticsSyncOptions,
    OwnerAuthorization,
    OwnerConnection,
    connect_owner_youtube,
    load_latest_owner_geography,
    load_owner_sync_state,
    sync_owner_analytics,
)
from obify.storage import ChannelRef


YOUTUBE_CHANNEL_ID = "UC1234567890123456789012"


class MemoryCredentialStore:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def get(self, username: str) -> str | None:
        return self.values.get(username)

    def set(self, username: str, credential_json: str) -> None:
        self.values[username] = credential_json

    def delete(self, username: str) -> bool:
        return self.values.pop(username, None) is not None


class FakeAuthorizer:
    def authorize(
        self,
        *,
        client_secrets_file: Path,
        expected_channel_id: str,
    ) -> OwnerAuthorization:
        return OwnerAuthorization(
            youtube_channel_id=expected_channel_id,
            channel_title="Currency Gap",
            credential_json=json.dumps(
                {
                    "refresh_token": "initial-refresh",
                    "client_id": "client-id",
                    "client_secret": "client-secret",
                }
            ),
        )


class FakeOwnerAnalyticsApi:
    def __init__(self) -> None:
        self.report_calls: list[dict[str, Any]] = []
        self.video_calls: list[tuple[str, ...]] = []
        self.closed = False

    def query_report(self, **kwargs) -> dict[str, Any]:
        self.report_calls.append(kwargs)
        if kwargs["dimensions"] == ("video",):
            return {
                "columnHeaders": [
                    {"name": "video"},
                    *({"name": item} for item in kwargs["metrics"]),
                ],
                "rows": [
                    [
                        "video-001",
                        1200,
                        900,
                        135,
                        56.5,
                        24,
                        3,
                        80,
                        12,
                        6,
                    ],
                    [
                        "video-002",
                        600,
                        300,
                        90,
                        42.0,
                        8,
                        1,
                        25,
                        4,
                        2,
                    ],
                ],
            }
        return {
            "columnHeaders": [
                {"name": "country"},
                *({"name": item} for item in kwargs["metrics"]),
            ],
            "rows": [
                ["US", 900, 600, 120, 50.0],
                ["GB", 300, 150, 90, 45.0],
            ],
        }

    def list_videos(self, video_ids: tuple[str, ...]) -> dict[str, Any]:
        self.video_calls.append(video_ids)
        return {
            "items": [
                {
                    "id": "video-001",
                    "snippet": {
                        "title": "The First Video",
                        "publishedAt": "2026-05-01T12:00:00Z",
                    },
                    "contentDetails": {"duration": "PT10M30S"},
                },
                {
                    "id": "video-002",
                    "snippet": {
                        "title": "The Second Video",
                        "publishedAt": "2026-06-01T12:00:00Z",
                    },
                    "contentDetails": {"duration": "PT8M"},
                },
            ]
        }

    def credential_json(self) -> str:
        return json.dumps(
            {
                "refresh_token": "rotated-refresh",
                "client_id": "client-id",
                "client_secret": "client-secret",
            }
        )

    def close(self) -> None:
        self.closed = True


class NoNetworkOwnerAnalyticsApi(FakeOwnerAnalyticsApi):
    def query_report(self, **kwargs) -> dict[str, Any]:
        raise AssertionError("cached sync must not query YouTube")

    def list_videos(self, video_ids: tuple[str, ...]) -> dict[str, Any]:
        raise AssertionError("cached sync must not query YouTube")


def test_owner_sync_normalizes_video_and_geography_snapshots(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    connection = _connection(channel)
    api = FakeOwnerAnalyticsApi()

    result = sync_owner_analytics(
        channel,
        connection=connection,
        api=api,
        options=OwnerAnalyticsSyncOptions(
            lookback_days=30,
            reporting_lag_days=2,
            max_videos=500,
            captured_at="2026-07-22T12:00:00Z",
        ),
        today=date(2026, 7, 22),
    )

    assert result.start_date == "2026-06-21"
    assert result.end_date == "2026-07-20"
    assert result.observation_window == "rolling_30_days"
    assert len(result.snapshots) == 2
    first = result.snapshots[0]
    assert first.video_id == "video-001"
    assert first.title == "The First Video"
    assert first.duration_sec == 630.0
    assert first.views == 1200
    assert first.watch_time_hours == 15.0
    assert first.average_view_duration_sec == 135.0
    assert first.average_percentage_viewed == 0.565
    assert first.subscribers_gained == 24
    assert first.metadata["subscribers_lost"] == 3
    assert first.metadata["likes"] == 80
    assert first.source_type == "youtube_analytics_api"
    assert first.missing_metrics == ("impressions", "impressions_ctr")

    assert [item.country_code for item in result.geography.countries] == ["US", "GB"]
    assert result.geography.countries[0].view_share == 0.75
    assert result.geography.countries[1].watch_time_hours == 2.5
    assert len(load_performance_snapshots(channel)) == 2
    state = load_owner_sync_state(channel)
    assert state is not None
    assert state.sync_id == result.sync_id
    assert state.video_count == 2
    latest_geography = load_latest_owner_geography(channel)
    assert latest_geography is not None
    assert latest_geography.snapshot_id == result.geography.snapshot_id

    workspace_text = "\n".join(
        path.read_text(encoding="utf-8") for path in channel.analytics_dir.rglob("*.json")
    )
    assert "rotated-refresh" not in workspace_text
    assert "initial-refresh" not in workspace_text
    assert "client-secret" not in workspace_text


def test_owner_sync_reuses_matching_window_without_network(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    connection = _connection(channel)
    options = OwnerAnalyticsSyncOptions(
        lookback_days=30,
        reporting_lag_days=2,
        captured_at="2026-07-22T12:00:00Z",
    )
    first = sync_owner_analytics(
        channel,
        connection=connection,
        api=FakeOwnerAnalyticsApi(),
        options=options,
        today=date(2026, 7, 22),
    )

    reused = sync_owner_analytics(
        channel,
        connection=connection,
        api=NoNetworkOwnerAnalyticsApi(),
        options=options,
        today=date(2026, 7, 22),
    )

    assert reused.reused is True
    assert reused.sync_id == first.sync_id
    assert reused.snapshots == first.snapshots


def test_owner_sync_refresh_creates_a_new_capture(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    connection = _connection(channel)
    first = sync_owner_analytics(
        channel,
        connection=connection,
        api=FakeOwnerAnalyticsApi(),
        options=OwnerAnalyticsSyncOptions(captured_at="2026-07-22T12:00:00Z"),
        today=date(2026, 7, 22),
    )
    refreshed = sync_owner_analytics(
        channel,
        connection=connection,
        api=FakeOwnerAnalyticsApi(),
        options=OwnerAnalyticsSyncOptions(
            refresh=True,
            captured_at="2026-07-22T13:00:00Z",
        ),
        today=date(2026, 7, 22),
    )

    assert refreshed.reused is False
    assert refreshed.sync_id != first.sync_id
    assert len(load_performance_snapshots(channel)) == 4


@pytest.mark.parametrize(
    ("options", "message"),
    [
        (
            OwnerAnalyticsSyncOptions(start_date="2026-07-01"),
            "must be provided together",
        ),
        (
            OwnerAnalyticsSyncOptions(
                start_date="2026-07-23",
                end_date="2026-07-24",
            ),
            "cannot be in the future",
        ),
        (
            OwnerAnalyticsSyncOptions(
                start_date="2026-07-20",
                end_date="2026-07-01",
            ),
            "must not follow",
        ),
    ],
)
def test_owner_sync_rejects_invalid_windows(
    tmp_path: Path,
    options: OwnerAnalyticsSyncOptions,
    message: str,
) -> None:
    with pytest.raises(OwnerAnalyticsSyncError, match=message):
        sync_owner_analytics(
            _channel(tmp_path),
            connection=_connection(_channel(tmp_path)),
            api=FakeOwnerAnalyticsApi(),
            options=options,
            today=date(2026, 7, 22),
        )


def test_google_owner_analytics_adapter_builds_expected_queries() -> None:
    captured: dict[str, Any] = {}

    class Request:
        def execute(self, *, num_retries: int):
            captured["num_retries"] = num_retries
            return {"columnHeaders": [], "rows": []}

    class Reports:
        def query(self, **kwargs):
            captured["query"] = kwargs
            return Request()

    class AnalyticsService:
        def reports(self):
            return Reports()

    class Videos:
        def list(self, **kwargs):
            captured["videos"] = kwargs
            return Request()

    class DataService:
        def videos(self):
            return Videos()

    credentials = SimpleNamespace(to_json=lambda: json.dumps({"refresh_token": "refresh"}))
    api = GoogleOwnerAnalyticsApi(
        analytics_service=AnalyticsService(),
        data_service=DataService(),
        credentials=credentials,
        num_retries=4,
    )

    api.query_report(
        channel_id=YOUTUBE_CHANNEL_ID,
        start_date="2026-06-01",
        end_date="2026-06-30",
        dimensions=("video",),
        metrics=("views",),
        max_results=200,
        start_index=1,
        sort="-views",
    )
    api.list_videos(("video-001",))

    assert captured["query"] == {
        "ids": f"channel=={YOUTUBE_CHANNEL_ID}",
        "startDate": "2026-06-01",
        "endDate": "2026-06-30",
        "dimensions": "video",
        "metrics": "views",
        "maxResults": 200,
        "startIndex": 1,
        "sort": "-views",
    }
    assert captured["videos"] == {
        "part": "snippet,contentDetails",
        "id": "video-001",
    }
    assert captured["num_retries"] == 4


def test_google_owner_analytics_adapter_returns_secret_free_401_error() -> None:
    class Unauthorized(Exception):
        def __init__(self) -> None:
            self.resp = SimpleNamespace(status=401)

    class Request:
        def execute(self, *, num_retries: int):
            raise Unauthorized()

    class Reports:
        def query(self, **kwargs):
            return Request()

    service = SimpleNamespace(reports=lambda: Reports())
    api = GoogleOwnerAnalyticsApi(
        analytics_service=service,
        data_service=SimpleNamespace(),
        credentials=SimpleNamespace(to_json=lambda: "{}"),
    )

    with pytest.raises(OwnerAnalyticsApiError, match="expired or was revoked") as caught:
        api.query_report(
            channel_id=YOUTUBE_CHANNEL_ID,
            start_date="2026-06-01",
            end_date="2026-06-30",
            dimensions=("video",),
            metrics=("views",),
            max_results=10,
        )
    assert "token" not in str(caught.value).casefold()


def test_google_owner_analytics_adapter_surfaces_safe_403_reason() -> None:
    class Forbidden(Exception):
        def __init__(self) -> None:
            self.resp = SimpleNamespace(status=403)
            self.content = json.dumps(
                {
                    "error": {
                        "code": 403,
                        "message": "private provider detail",
                        "errors": [
                            {
                                "reason": "accessNotConfigured",
                                "message": "private provider detail",
                            }
                        ],
                    }
                }
            ).encode("utf-8")

    class Request:
        def execute(self, *, num_retries: int):
            raise Forbidden()

    class Reports:
        def query(self, **kwargs):
            return Request()

    service = SimpleNamespace(reports=lambda: Reports())
    api = GoogleOwnerAnalyticsApi(
        analytics_service=service,
        data_service=SimpleNamespace(),
        credentials=SimpleNamespace(to_json=lambda: "{}"),
    )

    with pytest.raises(OwnerAnalyticsApiError, match="accessNotConfigured") as caught:
        api.query_report(
            channel_id=YOUTUBE_CHANNEL_ID,
            start_date="2026-06-01",
            end_date="2026-06-30",
            dimensions=("video",),
            metrics=("views",),
            max_results=10,
        )
    assert "private provider detail" not in str(caught.value)


def test_owner_sync_settings_load_defaults_and_overrides(tmp_path: Path) -> None:
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        yaml.safe_dump(
            {
                "youtube": {
                    "owner": {
                        "lookback_days": 45,
                        "reporting_lag_days": 3,
                        "max_videos": 750,
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    owner = load_settings(settings_path).youtube.owner
    assert owner.lookback_days == 45
    assert owner.reporting_lag_days == 3
    assert owner.max_videos == 750


def test_youtube_sync_cli_updates_secure_credential_and_status(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    channel = _channel(tmp_path)
    client_file = tmp_path / "client.json"
    client_file.write_text("{}", encoding="utf-8")
    store = MemoryCredentialStore()
    connect_owner_youtube(
        channel,
        expected_channel_id=YOUTUBE_CHANNEL_ID,
        client_secrets_file=client_file,
        authorizer=FakeAuthorizer(),
        credential_store=store,
        connected_at="2026-07-22T10:00:00Z",
    )
    api = FakeOwnerAnalyticsApi()
    monkeypatch.setattr(intelligence_commands, "_owner_credential_store", lambda: store)
    monkeypatch.setattr(
        intelligence_commands,
        "_owner_analytics_api",
        lambda credential_json, *, num_retries: api,
    )
    runner = CliRunner()

    synced = runner.invoke(
        cli,
        [
            "--content-root",
            str(tmp_path),
            "youtube",
            "sync",
            "demo",
            "--days",
            "30",
            "--json",
        ],
    )

    assert synced.exit_code == 0, synced.output
    payload = json.loads(synced.output)
    assert payload["status"] == "synced"
    assert payload["video_count"] == 2
    assert payload["country_count"] == 2
    assert payload["observation_window"] == "rolling_30_days"
    assert "refresh" not in synced.output.casefold()
    assert "rotated-refresh" in next(iter(store.values.values()))
    assert api.closed is True

    def fail_if_client_is_built(credential_json: str, *, num_retries: int):
        raise AssertionError("cached sync must not initialize Google API services")

    monkeypatch.setattr(
        intelligence_commands,
        "_owner_analytics_api",
        fail_if_client_is_built,
    )
    reused = runner.invoke(
        cli,
        [
            "--content-root",
            str(tmp_path),
            "youtube",
            "sync",
            "demo",
            "--days",
            "30",
            "--json",
        ],
    )
    assert reused.exit_code == 0, reused.output
    assert json.loads(reused.output)["status"] == "reused"

    status = runner.invoke(
        cli,
        [
            "--content-root",
            str(tmp_path),
            "youtube",
            "status",
            "demo",
            "--json",
        ],
    )
    assert status.exit_code == 0, status.output
    status_payload = json.loads(status.output)
    assert status_payload["state"] == "connected"
    assert status_payload["analytics_sync"]["video_count"] == 2
    assert "rotated-refresh" not in status.output


def _channel(tmp_path: Path) -> ChannelRef:
    root = tmp_path / "channels" / "demo"
    root.mkdir(parents=True, exist_ok=True)
    return ChannelRef(root=root, channel_id="demo")


def _connection(channel: ChannelRef) -> OwnerConnection:
    return OwnerConnection(
        connection_id="youtube-owner-test",
        channel_id=channel.channel_id,
        youtube_channel_id=YOUTUBE_CHANNEL_ID,
        channel_title="Currency Gap",
        connected_at="2026-07-22T10:00:00Z",
        verified_at="2026-07-22T10:00:00Z",
        scopes=GOOGLE_OWNER_SCOPES,
        credential_username="channel-test",
    )
