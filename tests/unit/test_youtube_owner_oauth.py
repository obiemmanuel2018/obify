from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from click.testing import CliRunner

from obify.app.cli import intelligence_commands
from obify.app.cli.main import cli
from obify.app.settings import SettingsError, load_settings
from obify.intelligence.youtube.owner import (
    GOOGLE_OWNER_SCOPES,
    GoogleOwnerYouTubeAuthorizer,
    OwnerAuthorization,
    OwnerConnectionError,
    connect_owner_youtube,
    disconnect_owner_youtube,
    load_owner_connection,
    owner_connection_status,
    owner_connection_path,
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
    def __init__(self, *, channel_id: str = YOUTUBE_CHANNEL_ID, title: str = "Demo Channel"):
        self.channel_id = channel_id
        self.title = title
        self.calls: list[tuple[Path, str]] = []

    def authorize(
        self,
        *,
        client_secrets_file: Path,
        expected_channel_id: str,
    ) -> OwnerAuthorization:
        self.calls.append((client_secrets_file, expected_channel_id))
        return OwnerAuthorization(
            youtube_channel_id=self.channel_id,
            channel_title=self.title,
            credential_json=json.dumps(
                {
                    "refresh_token": "secure-refresh-token",
                    "client_id": "client-id",
                    "client_secret": "client-secret",
                }
            ),
        )


def test_connect_verifies_channel_and_keeps_secrets_out_of_workspace(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    client_file = _client_file(tmp_path)
    store = MemoryCredentialStore()
    authorizer = FakeAuthorizer()

    connection = connect_owner_youtube(
        channel,
        expected_channel_id=YOUTUBE_CHANNEL_ID,
        client_secrets_file=client_file,
        authorizer=authorizer,
        credential_store=store,
        connected_at="2026-07-22T12:00:00Z",
    )

    assert connection.youtube_channel_id == YOUTUBE_CHANNEL_ID
    assert authorizer.calls == [(client_file, YOUTUBE_CHANNEL_ID)]
    raw = owner_connection_path(channel).read_text(encoding="utf-8")
    assert "secure-refresh-token" not in raw
    assert "client-secret" not in raw
    assert load_owner_connection(channel) == connection
    status = owner_connection_status(channel, credential_store=store)
    assert status.state == "connected"
    assert status.credential_available is True


def test_connect_rejects_wrong_authorized_channel_without_saving(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    store = MemoryCredentialStore()

    with pytest.raises(OwnerConnectionError, match="different YouTube channel"):
        connect_owner_youtube(
            channel,
            expected_channel_id=YOUTUBE_CHANNEL_ID,
            client_secrets_file=_client_file(tmp_path),
            authorizer=FakeAuthorizer(channel_id="UCabcdefghijklmnopqrstuv"),
            credential_store=store,
        )

    assert store.values == {}
    assert not owner_connection_path(channel).exists()


def test_connect_requires_replace_for_existing_or_orphaned_state(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    client_file = _client_file(tmp_path)
    store = MemoryCredentialStore()
    first = connect_owner_youtube(
        channel,
        expected_channel_id=YOUTUBE_CHANNEL_ID,
        client_secrets_file=client_file,
        authorizer=FakeAuthorizer(title="First"),
        credential_store=store,
    )

    with pytest.raises(OwnerConnectionError, match="--replace"):
        connect_owner_youtube(
            channel,
            expected_channel_id=YOUTUBE_CHANNEL_ID,
            client_secrets_file=client_file,
            authorizer=FakeAuthorizer(title="Second"),
            credential_store=store,
        )

    second = connect_owner_youtube(
        channel,
        expected_channel_id=YOUTUBE_CHANNEL_ID,
        client_secrets_file=client_file,
        authorizer=FakeAuthorizer(title="Second"),
        credential_store=store,
        replace_existing=True,
        connected_at="2026-07-22T13:00:00Z",
    )
    assert first.connection_id != second.connection_id
    assert second.channel_title == "Second"


def test_status_and_disconnect_handle_incomplete_and_absent_state(tmp_path: Path) -> None:
    channel = _channel(tmp_path)
    store = MemoryCredentialStore()
    connection = connect_owner_youtube(
        channel,
        expected_channel_id=YOUTUBE_CHANNEL_ID,
        client_secrets_file=_client_file(tmp_path),
        authorizer=FakeAuthorizer(),
        credential_store=store,
    )
    store.values.clear()

    status = owner_connection_status(channel, credential_store=store)
    assert status.state == "incomplete"
    assert status.connection == connection

    disconnected = disconnect_owner_youtube(channel, credential_store=store)
    assert disconnected.metadata_removed is True
    assert disconnected.credential_removed is False
    assert owner_connection_status(channel, credential_store=store).state == "disconnected"


def test_owner_settings_load_file_and_environment_override(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    configured = tmp_path / "configured.json"
    environment = tmp_path / "environment.json"
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        yaml.safe_dump(
            {
                "youtube": {
                    "owner": {
                        "client_secrets_file": str(configured),
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    assert load_settings(settings_path).youtube.owner.client_secrets_file == configured
    monkeypatch.setenv("OBIFY_YOUTUBE_OAUTH_CLIENT_SECRETS", str(environment))
    assert load_settings(settings_path).youtube.owner.client_secrets_file == environment


def test_owner_settings_reject_unknown_keys(tmp_path: Path) -> None:
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        yaml.safe_dump({"youtube": {"owner": {"token": "do-not-store-here"}}}),
        encoding="utf-8",
    )
    with pytest.raises(SettingsError, match="youtube.owner contains unsupported"):
        load_settings(settings_path)


def test_google_authorizer_requests_read_only_scopes_and_matches_channel(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client_file = _client_file(tmp_path)
    credentials = SimpleNamespace(
        refresh_token="refresh",
        to_json=lambda: json.dumps({"refresh_token": "refresh"}),
    )
    captured: dict[str, object] = {}

    def run_local_server(**kwargs):
        captured["local_server"] = kwargs
        return credentials

    flow = SimpleNamespace(run_local_server=run_local_server)

    from google_auth_oauthlib.flow import InstalledAppFlow
    import googleapiclient.discovery

    def fake_from_client_secrets_file(path: str, *, scopes):
        captured["path"] = path
        captured["scopes"] = tuple(scopes)
        return flow

    class FakeRequest:
        def execute(self):
            return {
                "items": [
                    {
                        "id": YOUTUBE_CHANNEL_ID,
                        "snippet": {"title": "Verified Channel"},
                    }
                ]
            }

    class FakeChannels:
        def list(self, **kwargs):
            captured["list"] = kwargs
            return FakeRequest()

    class FakeService:
        def channels(self):
            return FakeChannels()

        def close(self):
            captured["closed"] = True

    monkeypatch.setattr(
        InstalledAppFlow,
        "from_client_secrets_file",
        fake_from_client_secrets_file,
    )
    monkeypatch.setattr(
        googleapiclient.discovery,
        "build",
        lambda *args, **kwargs: FakeService(),
    )

    result = GoogleOwnerYouTubeAuthorizer().authorize(
        client_secrets_file=client_file,
        expected_channel_id=YOUTUBE_CHANNEL_ID,
    )

    assert result.channel_title == "Verified Channel"
    assert captured["scopes"] == GOOGLE_OWNER_SCOPES
    assert captured["local_server"]["timeout_seconds"] == 300
    assert captured["list"] == {"part": "snippet", "mine": True, "maxResults": 50}
    assert captured["closed"] is True


def test_youtube_owner_cli_connect_status_and_disconnect(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _channel(tmp_path)
    _market_profile(tmp_path)
    client_file = _client_file(tmp_path)
    store = MemoryCredentialStore()
    authorizer = FakeAuthorizer(title="Currency Gap")
    monkeypatch.setattr(intelligence_commands, "_owner_authorizer", lambda: authorizer)
    monkeypatch.setattr(intelligence_commands, "_owner_credential_store", lambda: store)
    runner = CliRunner()

    connected = runner.invoke(
        cli,
        [
            "--content-root",
            str(tmp_path),
            "youtube",
            "connect",
            "demo",
            "--client-secrets",
            str(client_file),
        ],
    )
    assert connected.exit_code == 0, connected.output
    assert "Connected YouTube channel: Currency Gap" in connected.output
    assert "secure-refresh-token" not in connected.output

    status = runner.invoke(
        cli,
        ["--content-root", str(tmp_path), "youtube", "status", "demo"],
    )
    assert status.exit_code == 0, status.output
    assert "YouTube owner connection: connected" in status.output
    assert YOUTUBE_CHANNEL_ID in status.output

    disconnected = runner.invoke(
        cli,
        ["--content-root", str(tmp_path), "youtube", "disconnect", "demo", "--yes"],
    )
    assert disconnected.exit_code == 0, disconnected.output
    assert "connection removed" in disconnected.output
    assert "learning history were not deleted" in disconnected.output


def test_youtube_owner_cli_auto_detects_desktop_client_beside_settings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _channel(tmp_path)
    _market_profile(tmp_path)
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    settings_path = config_dir / "settings.yaml"
    settings_path.write_text("{}\n", encoding="utf-8")
    client_file = config_dir / "youtube-oauth-client.json"
    _write_desktop_client(client_file)
    store = MemoryCredentialStore()
    authorizer = FakeAuthorizer(title="Currency Gap")
    monkeypatch.setattr(intelligence_commands, "_owner_authorizer", lambda: authorizer)
    monkeypatch.setattr(intelligence_commands, "_owner_credential_store", lambda: store)

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "--content-root",
            str(tmp_path),
            "youtube",
            "connect",
            "demo",
        ],
    )

    assert result.exit_code == 0, result.output
    assert authorizer.calls == [(client_file, YOUTUBE_CHANNEL_ID)]


def test_youtube_owner_cli_refuses_ambiguous_auto_detected_clients(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _channel(tmp_path)
    _market_profile(tmp_path)
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    settings_path = config_dir / "settings.yaml"
    settings_path.write_text("{}\n", encoding="utf-8")
    _write_desktop_client(config_dir / "client_secret_one.json")
    _write_desktop_client(config_dir / "client_secret_two.json")
    authorizer = FakeAuthorizer()
    monkeypatch.setattr(intelligence_commands, "_owner_authorizer", lambda: authorizer)

    result = CliRunner().invoke(
        cli,
        [
            "--settings",
            str(settings_path),
            "--content-root",
            str(tmp_path),
            "youtube",
            "connect",
            "demo",
        ],
    )

    assert result.exit_code != 0
    assert "Multiple Google OAuth Desktop client files were found" in result.output
    assert "--client-secrets" in result.output
    assert authorizer.calls == []


def _channel(tmp_path: Path) -> ChannelRef:
    root = tmp_path / "channels" / "demo"
    root.mkdir(parents=True, exist_ok=True)
    return ChannelRef(root=root, channel_id="demo")


def _client_file(tmp_path: Path) -> Path:
    path = tmp_path / "oauth-client.json"
    path.write_text("{}", encoding="utf-8")
    return path


def _write_desktop_client(path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "installed": {
                    "client_id": "desktop-client-id",
                    "client_secret": "desktop-client-secret",
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                }
            }
        ),
        encoding="utf-8",
    )


def _market_profile(tmp_path: Path) -> None:
    path = tmp_path / "channels" / "demo" / "strategy" / "market-profile.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(
            {
                "schema_version": 1,
                "channel_id": "demo",
                "niche": "cross-border money",
                "audience": "international workers",
                "language": "en",
                "regions": ["US"],
                "formats": ["long_form"],
                "horizon_days": 90,
                "seed_topics": ["hidden banking fees"],
                "seed_queries": [],
                "exclusions": [],
                "own_channel_id": YOUTUBE_CHANNEL_ID,
                "tracked_channel_ids": [],
                "objectives": ["Help viewers avoid expensive mistakes."],
                "max_queries": 20,
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
