from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from obify.intelligence.shared.io_safety import read_bounded_text
from obify.intelligence.youtube.owner.credentials import OwnerCredentialStore
from obify.intelligence.youtube.owner.oauth import OwnerYouTubeAuthorizer
from obify.storage import ChannelRef


OwnerConnectionState = Literal["connected", "disconnected", "incomplete"]


class OwnerConnectionError(RuntimeError):
    """Raised when an owner-channel OAuth connection cannot be managed safely."""


@dataclass(frozen=True)
class OwnerConnection:
    connection_id: str
    channel_id: str
    youtube_channel_id: str
    channel_title: str
    connected_at: str
    verified_at: str
    scopes: tuple[str, ...]
    credential_username: str
    schema_version: int = 1


@dataclass(frozen=True)
class OwnerConnectionStatus:
    state: OwnerConnectionState
    credential_available: bool
    connection: OwnerConnection | None = None
    detail: str = ""


@dataclass(frozen=True)
class OwnerCredentialSession:
    connection: OwnerConnection
    credential_json: str = field(repr=False)


@dataclass(frozen=True)
class OwnerDisconnectResult:
    metadata_removed: bool
    credential_removed: bool

    @property
    def changed(self) -> bool:
        return self.metadata_removed or self.credential_removed


def owner_connection_path(channel: ChannelRef) -> Path:
    return channel.analytics_api_dir / "owner-connection.json"


def owner_credential_username(channel: ChannelRef) -> str:
    identity = f"{channel.root.resolve()}::{channel.channel_id}".encode("utf-8")
    return "channel-" + hashlib.sha256(identity).hexdigest()[:32]


def connect_owner_youtube(
    channel: ChannelRef,
    *,
    expected_channel_id: str,
    client_secrets_file: Path,
    authorizer: OwnerYouTubeAuthorizer,
    credential_store: OwnerCredentialStore,
    replace_existing: bool = False,
    connected_at: str | None = None,
) -> OwnerConnection:
    expected = expected_channel_id.strip()
    if not expected:
        raise OwnerConnectionError(
            "Set own_channel_id in strategy/market-profile.yaml before connecting YouTube."
        )
    client_file = Path(client_secrets_file).expanduser()
    if not client_file.is_file():
        raise OwnerConnectionError(
            "YouTube OAuth client secrets file was not found. Configure "
            "youtube.owner.client_secrets_file in global settings."
        )

    existing = load_owner_connection(channel)
    username = owner_credential_username(channel)
    existing_secret = credential_store.get(username)
    if (existing is not None or existing_secret is not None) and not replace_existing:
        raise OwnerConnectionError(
            "This channel already has YouTube OAuth state. Use --replace to reconnect it."
        )

    authorization = authorizer.authorize(
        client_secrets_file=client_file,
        expected_channel_id=expected,
    )
    if authorization.youtube_channel_id != expected:
        raise OwnerConnectionError(
            "Google returned a different YouTube channel than market-profile.yaml."
        )
    _validate_credential_json(authorization.credential_json)
    timestamp = _timestamp(connected_at)
    connection = OwnerConnection(
        connection_id=_connection_id(channel, expected, timestamp),
        channel_id=channel.channel_id,
        youtube_channel_id=expected,
        channel_title=authorization.channel_title,
        connected_at=timestamp,
        verified_at=timestamp,
        scopes=tuple(authorization.scopes),
        credential_username=username,
    )

    credential_store.set(username, authorization.credential_json)
    try:
        _write_connection(channel, connection)
    except Exception:
        if existing_secret is None:
            credential_store.delete(username)
        else:
            credential_store.set(username, existing_secret)
        raise
    return connection


def owner_connection_status(
    channel: ChannelRef,
    *,
    credential_store: OwnerCredentialStore,
) -> OwnerConnectionStatus:
    connection = load_owner_connection(channel)
    username = owner_credential_username(channel)
    credential_json = credential_store.get(username)
    credential_available = _credential_json_is_valid(credential_json)

    if connection is None and credential_json is None:
        return OwnerConnectionStatus(
            state="disconnected",
            credential_available=False,
            detail="No owner YouTube connection is configured.",
        )
    if connection is None:
        return OwnerConnectionStatus(
            state="incomplete",
            credential_available=credential_available,
            detail="A credential exists without channel connection metadata. Reconnect with --replace.",
        )
    if connection.channel_id != channel.channel_id or connection.credential_username != username:
        return OwnerConnectionStatus(
            state="incomplete",
            credential_available=credential_available,
            connection=connection,
            detail="The saved connection does not match this channel workspace.",
        )
    if not credential_available:
        return OwnerConnectionStatus(
            state="incomplete",
            credential_available=False,
            connection=connection,
            detail="Connection metadata exists, but its secure credential is unavailable.",
        )
    return OwnerConnectionStatus(
        state="connected",
        credential_available=True,
        connection=connection,
        detail="The owner YouTube connection is ready.",
    )


def require_owner_credential_session(
    channel: ChannelRef,
    *,
    credential_store: OwnerCredentialStore,
) -> OwnerCredentialSession:
    status = owner_connection_status(channel, credential_store=credential_store)
    if status.state != "connected" or status.connection is None:
        raise OwnerConnectionError(
            f"{status.detail} Connect with: obify youtube connect {channel.channel_id}"
        )
    credential_json = credential_store.get(status.connection.credential_username)
    if not _credential_json_is_valid(credential_json):
        raise OwnerConnectionError(
            "The secure YouTube credential is unavailable. Reconnect with --replace."
        )
    return OwnerCredentialSession(
        connection=status.connection,
        credential_json=credential_json or "",
    )


def disconnect_owner_youtube(
    channel: ChannelRef,
    *,
    credential_store: OwnerCredentialStore,
) -> OwnerDisconnectResult:
    username = owner_credential_username(channel)
    credential_removed = credential_store.delete(username)
    path = owner_connection_path(channel)
    metadata_removed = path.exists()
    if metadata_removed:
        path.unlink()
    return OwnerDisconnectResult(
        metadata_removed=metadata_removed,
        credential_removed=credential_removed,
    )


def load_owner_connection(channel: ChannelRef) -> OwnerConnection | None:
    path = owner_connection_path(channel)
    if not path.exists():
        return None
    try:
        raw = json.loads(read_bounded_text(path))
        if not isinstance(raw, dict):
            raise ValueError("connection is not a mapping")
        return _connection_from_mapping(raw)
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise OwnerConnectionError(
            f"{path}: owner YouTube connection metadata is malformed."
        ) from exc


def _connection_from_mapping(value: dict[str, Any]) -> OwnerConnection:
    scopes = value.get("scopes")
    if not isinstance(scopes, list) or not all(
        isinstance(item, str) and item.strip() for item in scopes
    ):
        raise ValueError("scopes must be a list of text values")
    schema_version = value.get("schema_version")
    if schema_version != 1:
        raise ValueError("unsupported schema version")
    required = (
        "connection_id",
        "channel_id",
        "youtube_channel_id",
        "channel_title",
        "connected_at",
        "verified_at",
        "credential_username",
    )
    strings = {}
    for field_name in required:
        item = value.get(field_name)
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"{field_name} must be text")
        strings[field_name] = item.strip()
    return OwnerConnection(
        **strings,
        scopes=tuple(item.strip() for item in scopes),
        schema_version=1,
    )


def _write_connection(channel: ChannelRef, connection: OwnerConnection) -> None:
    path = owner_connection_path(channel)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    payload = json.dumps(asdict(connection), indent=2, sort_keys=True, ensure_ascii=True) + chr(10)
    temporary.write_text(payload, encoding="utf-8")
    os.replace(temporary, path)


def _validate_credential_json(value: str) -> None:
    if not _credential_json_is_valid(value):
        raise OwnerConnectionError(
            "Google authorization did not provide a reusable offline credential."
        )


def _credential_json_is_valid(value: str | None) -> bool:
    if not value:
        return False
    try:
        raw = json.loads(value)
    except json.JSONDecodeError:
        return False
    if not isinstance(raw, dict):
        return False
    refresh_token = raw.get("refresh_token")
    return isinstance(refresh_token, str) and bool(refresh_token.strip())


def _connection_id(channel: ChannelRef, youtube_channel_id: str, connected_at: str) -> str:
    material = f"{channel.channel_id}|{youtube_channel_id}|{connected_at}".encode("utf-8")
    return "youtube-owner-" + hashlib.sha256(material).hexdigest()[:16]


def _timestamp(value: str | None) -> str:
    if value:
        candidate = value.strip().replace("Z", "+00:00")
        parsed = datetime.fromisoformat(candidate)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
