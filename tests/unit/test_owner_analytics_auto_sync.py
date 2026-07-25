from __future__ import annotations

from types import SimpleNamespace

from obify.app import owner_analytics
from obify.app.owner_analytics import auto_sync_owner_analytics
from obify.app.settings import Settings
from obify.intelligence.youtube.owner import (
    OwnerAnalyticsApiError,
    OwnerConnection,
    OwnerConnectionError,
    OwnerCredentialSession,
)
from obify.storage import ChannelRef


class MemoryCredentialStore:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def get(self, username: str) -> str | None:
        return self.values.get(username)

    def set(self, username: str, credential_json: str) -> None:
        self.values[username] = credential_json

    def delete(self, username: str) -> bool:
        return self.values.pop(username, None) is not None


def test_auto_sync_skips_cleanly_when_owner_channel_is_not_connected(
    tmp_path,
    monkeypatch,
) -> None:
    channel = ChannelRef(root=tmp_path / "channels" / "demo", channel_id="demo")
    monkeypatch.setattr(owner_analytics, "load_owner_connection", lambda _channel: None)

    result = auto_sync_owner_analytics(channel, Settings(content_root=tmp_path))

    assert result.status == "not_connected"
    assert result.warning == ""


def test_auto_sync_reuses_current_window_before_creating_google_api(
    tmp_path,
    monkeypatch,
) -> None:
    channel = ChannelRef(root=tmp_path / "channels" / "demo", channel_id="demo")
    connection = _connection()
    session = OwnerCredentialSession(connection=connection, credential_json='{"refresh_token":"x"}')
    cached = _sync_result(sync_id="sync-cached")
    monkeypatch.setattr(owner_analytics, "load_owner_connection", lambda _channel: connection)
    monkeypatch.setattr(
        owner_analytics,
        "require_owner_credential_session",
        lambda *_args, **_kwargs: session,
    )
    monkeypatch.setattr(
        owner_analytics,
        "load_reusable_owner_sync",
        lambda *_args, **_kwargs: cached,
    )

    result = auto_sync_owner_analytics(
        channel,
        Settings(content_root=tmp_path),
        credential_store=MemoryCredentialStore(),
        api_factory=lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("Google API must not be created for a reusable window")
        ),
    )

    assert result.status == "reused"
    assert result.sync_id == "sync-cached"
    assert result.video_count == 3


def test_auto_sync_refreshes_and_persists_rotated_credential(
    tmp_path,
    monkeypatch,
) -> None:
    channel = ChannelRef(root=tmp_path / "channels" / "demo", channel_id="demo")
    connection = _connection()
    session = OwnerCredentialSession(connection=connection, credential_json='{"refresh_token":"x"}')
    store = MemoryCredentialStore()
    calls: dict[str, object] = {}

    class Api:
        closed = False

        def credential_json(self) -> str:
            return '{"refresh_token":"rotated"}'

        def close(self) -> None:
            self.closed = True

    api = Api()
    monkeypatch.setattr(owner_analytics, "load_owner_connection", lambda _channel: connection)
    monkeypatch.setattr(
        owner_analytics,
        "require_owner_credential_session",
        lambda *_args, **_kwargs: session,
    )

    def reusable(_channel, *, connection, options):
        calls["reuse_refresh"] = options.refresh
        return None

    def sync(_channel, *, connection, api, options, progress):
        calls["sync_refresh"] = options.refresh
        progress("Downloading video performance")
        return _sync_result(sync_id="sync-fresh")

    monkeypatch.setattr(owner_analytics, "load_reusable_owner_sync", reusable)
    monkeypatch.setattr(owner_analytics, "sync_owner_analytics", sync)
    progress: list[str] = []

    result = auto_sync_owner_analytics(
        channel,
        Settings(content_root=tmp_path),
        refresh=True,
        credential_store=store,
        api_factory=lambda *_args, **_kwargs: api,
        progress=progress.append,
    )

    assert result.status == "synced"
    assert result.sync_id == "sync-fresh"
    assert calls == {"reuse_refresh": True, "sync_refresh": True}
    assert progress == ["Downloading video performance"]
    assert store.values[connection.credential_username] == '{"refresh_token":"rotated"}'
    assert api.closed is True


def test_auto_sync_fails_open_with_one_reconnect_action(
    tmp_path,
    monkeypatch,
) -> None:
    channel = ChannelRef(root=tmp_path / "channels" / "demo", channel_id="demo")
    connection = _connection()
    monkeypatch.setattr(owner_analytics, "load_owner_connection", lambda _channel: connection)
    monkeypatch.setattr(
        owner_analytics,
        "require_owner_credential_session",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            OwnerConnectionError("credential missing")
        ),
    )

    result = auto_sync_owner_analytics(
        channel,
        Settings(content_root=tmp_path),
        credential_store=MemoryCredentialStore(),
    )

    assert result.status == "unavailable"
    assert result.warning == (
        "Owner analytics authorization is unavailable. Run: "
        "obify youtube connect demo --replace"
    )


def test_auto_sync_preserves_sanitized_google_api_error(
    tmp_path,
    monkeypatch,
) -> None:
    channel = ChannelRef(root=tmp_path / "channels" / "demo", channel_id="demo")
    connection = _connection()
    session = OwnerCredentialSession(connection=connection, credential_json='{"refresh_token":"x"}')
    monkeypatch.setattr(owner_analytics, "load_owner_connection", lambda _channel: connection)
    monkeypatch.setattr(
        owner_analytics,
        "require_owner_credential_session",
        lambda *_args, **_kwargs: session,
    )
    monkeypatch.setattr(
        owner_analytics,
        "load_reusable_owner_sync",
        lambda *_args, **_kwargs: None,
    )

    result = auto_sync_owner_analytics(
        channel,
        Settings(content_root=tmp_path),
        credential_store=MemoryCredentialStore(),
        api_factory=lambda *_args, **_kwargs: (_ for _ in ()).throw(
            OwnerAnalyticsApiError("Enable YouTube Analytics API.")
        ),
    )

    assert result.status == "unavailable"
    assert result.warning.endswith("Details: Enable YouTube Analytics API.")


def _connection() -> OwnerConnection:
    return OwnerConnection(
        connection_id="connection-1",
        channel_id="demo",
        youtube_channel_id="UC123",
        channel_title="Demo",
        connected_at="2026-07-20T00:00:00Z",
        verified_at="2026-07-20T00:00:00Z",
        scopes=("scope",),
        credential_username="owner-demo",
    )


def _sync_result(*, sync_id: str):
    return SimpleNamespace(
        sync_id=sync_id,
        captured_at="2026-07-23T00:00:00Z",
        observation_window="rolling_90_days",
        snapshots=(object(), object(), object()),
        geography=SimpleNamespace(countries=(object(), object())),
    )
