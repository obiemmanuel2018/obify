from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


YOUTUBE_READONLY_SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
YOUTUBE_ANALYTICS_READONLY_SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"
YOUTUBE_SCOPES = (YOUTUBE_READONLY_SCOPE, YOUTUBE_ANALYTICS_READONLY_SCOPE)
DEFAULT_KEYRING_SERVICE = "obify.youtube"


class YouTubeOAuthError(ValueError):
    """Raised when optional YouTube authorization is missing or invalid."""


class CredentialStore(Protocol):
    def get(self, channel_id: str) -> str | None: ...

    def set(self, channel_id: str, credential_json: str) -> None: ...

    def delete(self, channel_id: str) -> None: ...


@dataclass(frozen=True)
class YouTubeConnectionStatus:
    channel_id: str
    connected: bool
    scopes: tuple[str, ...] = ()
    credential_store: str = "os_keyring"


class KeyringCredentialStore:
    """Store authorized-user credentials outside channel and project files."""

    def __init__(self, *, service_name: str = DEFAULT_KEYRING_SERVICE) -> None:
        self.service_name = service_name

    def get(self, channel_id: str) -> str | None:
        keyring = _keyring()
        try:
            return keyring.get_password(self.service_name, _account(channel_id))
        except Exception as exc:  # pragma: no cover - backend-specific failures
            raise YouTubeOAuthError(
                f"Could not read YouTube credentials from the OS keyring: {exc}"
            ) from exc

    def set(self, channel_id: str, credential_json: str) -> None:
        keyring = _keyring()
        try:
            keyring.set_password(self.service_name, _account(channel_id), credential_json)
        except Exception as exc:  # pragma: no cover - backend-specific failures
            raise YouTubeOAuthError(
                f"Could not store YouTube credentials in the OS keyring: {exc}"
            ) from exc

    def delete(self, channel_id: str) -> None:
        keyring = _keyring()
        try:
            keyring.delete_password(self.service_name, _account(channel_id))
        except Exception as exc:  # pragma: no cover - backend-specific failures
            password_delete_error = getattr(
                getattr(keyring, "errors", None), "PasswordDeleteError", ()
            )
            if password_delete_error and isinstance(exc, password_delete_error):
                return
            raise YouTubeOAuthError(
                f"Could not delete YouTube credentials from the OS keyring: {exc}"
            ) from exc


def connect_youtube_channel(
    channel_id: str,
    client_secrets_path: Path,
    *,
    store: CredentialStore | None = None,
    open_browser: bool = True,
) -> YouTubeConnectionStatus:
    path = Path(client_secrets_path)
    if not path.exists() or not path.is_file():
        raise YouTubeOAuthError(f"OAuth client secrets file does not exist: {path}")
    InstalledAppFlow = _installed_app_flow()
    try:
        flow = InstalledAppFlow.from_client_secrets_file(str(path), scopes=YOUTUBE_SCOPES)
        credentials = flow.run_local_server(
            port=0,
            open_browser=open_browser,
            access_type="offline",
            prompt="consent",
        )
    except Exception as exc:
        raise YouTubeOAuthError(f"YouTube authorization failed: {type(exc).__name__}") from exc
    granted = tuple(sorted(set(getattr(credentials, "scopes", None) or YOUTUBE_SCOPES)))
    missing = sorted(set(YOUTUBE_SCOPES) - set(granted))
    if missing:
        raise YouTubeOAuthError(
            "Authorization did not grant required read-only scope(s): " + ", ".join(missing)
        )
    credential_json = credentials.to_json()
    _validate_credential_payload(credential_json)
    (store or KeyringCredentialStore()).set(channel_id, credential_json)
    return YouTubeConnectionStatus(channel_id=channel_id, connected=True, scopes=granted)


def authorized_youtube_credentials(
    channel_id: str,
    *,
    store: CredentialStore | None = None,
) -> Any:
    credential_store = store or KeyringCredentialStore()
    credential_json = credential_store.get(channel_id)
    if not credential_json:
        raise YouTubeOAuthError(
            f"YouTube is not connected for {channel_id!r}. Run: obify youtube connect {channel_id} --client-secrets <file>"
        )
    payload = _validate_credential_payload(credential_json)
    Credentials = _google_credentials()
    try:
        credentials = Credentials.from_authorized_user_info(payload, scopes=YOUTUBE_SCOPES)
        if not credentials.valid:
            if not credentials.refresh_token:
                raise YouTubeOAuthError(
                    "Stored YouTube credentials have no refresh token; reconnect the channel."
                )
            Request = _google_auth_request()
            credentials.refresh(Request())
            credential_store.set(channel_id, credentials.to_json())
    except YouTubeOAuthError:
        raise
    except Exception as exc:
        raise YouTubeOAuthError(
            f"Could not refresh YouTube authorization: {type(exc).__name__}"
        ) from exc
    return credentials


def youtube_connection_status(
    channel_id: str,
    *,
    store: CredentialStore | None = None,
) -> YouTubeConnectionStatus:
    credential_json = (store or KeyringCredentialStore()).get(channel_id)
    if not credential_json:
        return YouTubeConnectionStatus(channel_id=channel_id, connected=False)
    payload = _validate_credential_payload(credential_json)
    scopes = tuple(sorted(str(value) for value in payload.get("scopes") or ()))
    return YouTubeConnectionStatus(channel_id=channel_id, connected=True, scopes=scopes)


def disconnect_youtube_channel(
    channel_id: str,
    *,
    store: CredentialStore | None = None,
) -> YouTubeConnectionStatus:
    (store or KeyringCredentialStore()).delete(channel_id)
    return YouTubeConnectionStatus(channel_id=channel_id, connected=False)


def _validate_credential_payload(value: str) -> dict[str, Any]:
    try:
        payload = json.loads(value)
    except json.JSONDecodeError as exc:
        raise YouTubeOAuthError(
            "Stored YouTube credentials are malformed; reconnect the channel."
        ) from exc
    if not isinstance(payload, dict) or not payload.get("refresh_token"):
        raise YouTubeOAuthError("Stored YouTube credentials are incomplete; reconnect the channel.")
    return payload


def _keyring():
    try:
        import keyring
    except ImportError as exc:  # pragma: no cover - exercised through dependency error tests
        raise YouTubeOAuthError(
            "YouTube OAuth requires the optional dependency set: pip install 'obify[youtube]'."
        ) from exc
    return keyring


def _installed_app_flow():
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as exc:  # pragma: no cover
        raise YouTubeOAuthError(
            "YouTube OAuth requires the optional dependency set: pip install 'obify[youtube]'."
        ) from exc
    return InstalledAppFlow


def _google_credentials():
    try:
        from google.oauth2.credentials import Credentials
    except ImportError as exc:  # pragma: no cover
        raise YouTubeOAuthError(
            "YouTube OAuth requires the optional dependency set: pip install 'obify[youtube]'."
        ) from exc
    return Credentials


def _google_auth_request():
    try:
        from google.auth.transport.requests import Request
    except ImportError as exc:  # pragma: no cover
        raise YouTubeOAuthError(
            "YouTube OAuth requires the optional dependency set: pip install 'obify[youtube]'."
        ) from exc
    return Request


def _account(channel_id: str) -> str:
    cleaned = " ".join(channel_id.split()).strip()
    if not cleaned:
        raise YouTubeOAuthError("channel_id is required for credential storage.")
    return f"channel:{cleaned}"
