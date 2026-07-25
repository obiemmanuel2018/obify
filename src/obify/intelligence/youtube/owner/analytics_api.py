from __future__ import annotations

import json
from typing import Any, Protocol

from obify.intelligence.youtube.owner.oauth import GOOGLE_OWNER_SCOPES


OWNER_VIDEO_METRICS = (
    "views",
    "estimatedMinutesWatched",
    "averageViewDuration",
    "averageViewPercentage",
    "subscribersGained",
    "subscribersLost",
    "likes",
    "comments",
    "shares",
)
OWNER_GEOGRAPHY_METRICS = (
    "views",
    "estimatedMinutesWatched",
    "averageViewDuration",
    "averageViewPercentage",
)


class OwnerAnalyticsApiError(RuntimeError):
    """Raised when owner YouTube analytics cannot be retrieved safely."""


class OwnerAnalyticsApi(Protocol):
    def query_report(
        self,
        *,
        channel_id: str,
        start_date: str,
        end_date: str,
        dimensions: tuple[str, ...],
        metrics: tuple[str, ...],
        max_results: int,
        start_index: int = 1,
        sort: str | None = None,
    ) -> dict[str, Any]: ...

    def list_videos(self, video_ids: tuple[str, ...]) -> dict[str, Any]: ...

    def credential_json(self) -> str: ...

    def close(self) -> None: ...


class GoogleOwnerAnalyticsApi:
    """OAuth-backed adapter for owned-channel Analytics and video metadata."""

    def __init__(
        self,
        *,
        analytics_service: Any,
        data_service: Any,
        credentials: Any,
        num_retries: int = 3,
    ) -> None:
        self.analytics_service = analytics_service
        self.data_service = data_service
        self.credentials = credentials
        self.num_retries = max(0, num_retries)

    def query_report(
        self,
        *,
        channel_id: str,
        start_date: str,
        end_date: str,
        dimensions: tuple[str, ...],
        metrics: tuple[str, ...],
        max_results: int,
        start_index: int = 1,
        sort: str | None = None,
    ) -> dict[str, Any]:
        if not channel_id.strip():
            raise OwnerAnalyticsApiError("Owner analytics requires a YouTube channel ID.")
        if not dimensions or not metrics:
            raise OwnerAnalyticsApiError("Owner analytics requires dimensions and metrics.")
        if not 1 <= max_results <= 200:
            raise OwnerAnalyticsApiError("Owner analytics max_results must be between 1 and 200.")
        parameters: dict[str, Any] = {
            "ids": f"channel=={channel_id}",
            "startDate": start_date,
            "endDate": end_date,
            "dimensions": ",".join(dimensions),
            "metrics": ",".join(metrics),
            "maxResults": max_results,
            "startIndex": max(1, start_index),
        }
        if sort:
            parameters["sort"] = sort
        request = self.analytics_service.reports().query(**parameters)
        return _execute(
            request,
            num_retries=self.num_retries,
            operation="Analytics reports.query",
        )

    def list_videos(self, video_ids: tuple[str, ...]) -> dict[str, Any]:
        if not video_ids or len(video_ids) > 50 or any(not item.strip() for item in video_ids):
            raise OwnerAnalyticsApiError(
                "Owner videos.list requires between 1 and 50 non-empty IDs."
            )
        request = self.data_service.videos().list(
            part="snippet,contentDetails",
            id=",".join(video_ids),
        )
        return _execute(
            request,
            num_retries=self.num_retries,
            operation="Data API videos.list",
        )

    def credential_json(self) -> str:
        return self.credentials.to_json()

    def close(self) -> None:
        for service in (self.analytics_service, self.data_service):
            close = getattr(service, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass


def build_owner_analytics_api(
    credential_json: str,
    *,
    num_retries: int = 3,
) -> GoogleOwnerAnalyticsApi:
    try:
        raw = json.loads(credential_json)
    except (TypeError, json.JSONDecodeError) as exc:
        raise OwnerAnalyticsApiError(
            "The secure YouTube credential is malformed. Reconnect with --replace."
        ) from exc
    if not isinstance(raw, dict):
        raise OwnerAnalyticsApiError(
            "The secure YouTube credential is malformed. Reconnect with --replace."
        )
    try:
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        credentials = Credentials.from_authorized_user_info(
            raw,
            scopes=GOOGLE_OWNER_SCOPES,
        )
        analytics_service = build(
            "youtubeAnalytics",
            "v2",
            credentials=credentials,
            cache_discovery=False,
        )
        data_service = build(
            "youtube",
            "v3",
            credentials=credentials,
            cache_discovery=False,
        )
    except ImportError as exc:
        raise OwnerAnalyticsApiError(
            "YouTube analytics sync requires: pip install 'obify[youtube]'."
        ) from exc
    except Exception as exc:
        raise OwnerAnalyticsApiError(
            "Could not initialize the owner YouTube analytics client. Reconnect if the "
            "OAuth application or credential changed."
        ) from exc
    return GoogleOwnerAnalyticsApi(
        analytics_service=analytics_service,
        data_service=data_service,
        credentials=credentials,
        num_retries=num_retries,
    )


def _execute(request: Any, *, num_retries: int, operation: str) -> dict[str, Any]:
    try:
        payload = request.execute(num_retries=num_retries)
    except Exception as exc:
        status = getattr(getattr(exc, "resp", None), "status", None)
        if status == 401:
            message = (
                "The owner YouTube connection expired or was revoked. "
                "Reconnect with: obify youtube connect <channel> --replace"
            )
        elif status == 403:
            reason = _google_error_reason(exc)
            reason_suffix = f" (Google reason: {reason})" if reason else ""
            message = (
                "Google denied owner analytics access. Enable YouTube Data API v3 and "
                f"YouTube Analytics API, then reconnect if required.{reason_suffix}"
            )
        else:
            suffix = f" (HTTP {status})" if status else ""
            message = f"Owner YouTube {operation} failed{suffix}: {type(exc).__name__}"
        raise OwnerAnalyticsApiError(message) from exc
    if not isinstance(payload, dict):
        raise OwnerAnalyticsApiError(f"Owner YouTube {operation} returned invalid data.")
    return payload

def _google_error_reason(exc: Exception) -> str:
    content = getattr(exc, "content", b"")
    if isinstance(content, bytes):
        try:
            content = content.decode("utf-8")
        except UnicodeDecodeError:
            return ""
    if not isinstance(content, str):
        return ""
    try:
        payload = json.loads(content)
    except json.JSONDecodeError:
        return ""
    error = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(error, dict):
        return ""
    candidates: list[object] = []
    legacy = error.get("errors")
    if isinstance(legacy, list):
        candidates.extend(
            item.get("reason")
            for item in legacy
            if isinstance(item, dict)
        )
    details = error.get("details")
    if isinstance(details, list):
        candidates.extend(
            item.get("reason")
            for item in details
            if isinstance(item, dict)
        )
    candidates.append(error.get("status"))
    for candidate in candidates:
        if not isinstance(candidate, str):
            continue
        reason = candidate.strip()[:80]
        if reason and all(
            character.isalnum() or character in "._-" for character in reason
        ):
            return reason
    return ""
