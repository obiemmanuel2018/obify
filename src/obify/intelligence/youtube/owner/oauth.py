from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from queue import Empty, Queue
from threading import Thread
from typing import Any, Protocol


GOOGLE_OWNER_SCOPES = (
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
)
_OAUTH_BROWSER_TIMEOUT_SECONDS = 300
_OAUTH_CANCEL_POLL_SECONDS = 0.2


class OwnerOAuthError(RuntimeError):
    """Raised when Google cannot authorize or identify the configured channel."""


@dataclass(frozen=True)
class OwnerAuthorization:
    youtube_channel_id: str
    channel_title: str
    credential_json: str
    scopes: tuple[str, ...] = GOOGLE_OWNER_SCOPES


class OwnerYouTubeAuthorizer(Protocol):
    def authorize(
        self,
        *,
        client_secrets_file: Path,
        expected_channel_id: str,
    ) -> OwnerAuthorization: ...


class GoogleOwnerYouTubeAuthorizer:
    """Authorize a desktop user and verify the channel returned by Google."""

    def authorize(
        self,
        *,
        client_secrets_file: Path,
        expected_channel_id: str,
    ) -> OwnerAuthorization:
        try:
            from google_auth_oauthlib.flow import InstalledAppFlow
            from googleapiclient.discovery import build
        except ImportError as exc:
            raise OwnerOAuthError(
                "Google OAuth support is unavailable. Install Obify with the youtube extra."
            ) from exc

        try:
            flow = InstalledAppFlow.from_client_secrets_file(
                str(client_secrets_file),
                scopes=GOOGLE_OWNER_SCOPES,
            )
            credentials = _run_local_server_cancellable(flow)
        except Exception as exc:
            raise OwnerOAuthError(
                "Google authorization did not complete. Confirm the OAuth desktop client file "
                "and try again."
            ) from exc

        service = None
        try:
            service = build("youtube", "v3", credentials=credentials, cache_discovery=False)
            response = service.channels().list(part="snippet", mine=True, maxResults=50).execute()
        except Exception as exc:
            raise OwnerOAuthError(
                "Google authorized the account, but Obify could not read its YouTube channel."
            ) from exc
        finally:
            close = getattr(service, "close", None)
            if callable(close):
                close()

        items = response.get("items") if isinstance(response, dict) else None
        items = items if isinstance(items, list) else []
        match = next(
            (
                item
                for item in items
                if isinstance(item, dict) and str(item.get("id") or "") == expected_channel_id
            ),
            None,
        )
        if match is None:
            raise OwnerOAuthError(
                "The authorized Google account does not manage the channel configured in "
                "market-profile.yaml."
            )
        if not credentials.refresh_token:
            raise OwnerOAuthError(
                "Google did not return an offline refresh token. Reconnect and approve access."
            )
        snippet = match.get("snippet") if isinstance(match.get("snippet"), dict) else {}
        return OwnerAuthorization(
            youtube_channel_id=expected_channel_id,
            channel_title=str(snippet.get("title") or expected_channel_id),
            credential_json=credentials.to_json(),
        )

def _run_local_server_cancellable(flow: Any) -> Any:
    outcome: Queue[tuple[bool, Any]] = Queue(maxsize=1)

    def authorize_in_worker() -> None:
        try:
            credentials = flow.run_local_server(
                host="localhost",
                port=0,
                open_browser=True,
                timeout_seconds=_OAUTH_BROWSER_TIMEOUT_SECONDS,
                access_type="offline",
                prompt="consent",
                authorization_prompt_message=(
                    "Your browser is opening so you can connect the YouTube channel."
                ),
                success_message=(
                    "YouTube authorization completed. You may close this browser window."
                ),
            )
        except BaseException as exc:
            outcome.put((False, exc))
        else:
            outcome.put((True, credentials))

    Thread(target=authorize_in_worker, name="obify-youtube-oauth", daemon=True).start()
    while True:
        try:
            succeeded, value = outcome.get(timeout=_OAUTH_CANCEL_POLL_SECONDS)
        except Empty:
            continue
        if succeeded:
            return value
        raise value
