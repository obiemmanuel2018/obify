from __future__ import annotations

from typing import Any, Protocol


class PublicYouTubeApiError(RuntimeError):
    """Raised when an API-key YouTube Data API request fails."""


class PublicYouTubeDataApi(Protocol):
    def search_videos(
        self,
        query: str,
        *,
        published_after: str,
        max_results: int,
        page_token: str | None = None,
        region_code: str | None = None,
        relevance_language: str | None = None,
        content_format: str = "all",
    ) -> dict[str, Any]: ...

    def list_videos(self, video_ids: tuple[str, ...]) -> dict[str, Any]: ...

    def list_channels(self, channel_ids: tuple[str, ...]) -> dict[str, Any]: ...

    def list_playlist_items(
        self,
        playlist_id: str,
        *,
        max_results: int,
        page_token: str | None = None,
    ) -> dict[str, Any]: ...


class GooglePublicYouTubeDataApi:
    """Small API-key-only adapter; it has no OAuth or Analytics API access."""

    def __init__(self, service: Any, *, num_retries: int = 3) -> None:
        self.service = service
        self.num_retries = max(0, num_retries)

    def search_videos(
        self,
        query: str,
        *,
        published_after: str,
        max_results: int,
        page_token: str | None = None,
        region_code: str | None = None,
        relevance_language: str | None = None,
        content_format: str = "all",
    ) -> dict[str, Any]:
        if not query.strip():
            raise PublicYouTubeApiError("search.list requires a non-empty query.")
        if not 1 <= max_results <= 50:
            raise PublicYouTubeApiError("search.list max_results must be between 1 and 50.")
        parameters: dict[str, Any] = {
            "part": "snippet",
            "q": query,
            "type": "video",
            "order": "relevance",
            "publishedAfter": published_after,
            "maxResults": max_results,
        }
        if page_token:
            parameters["pageToken"] = page_token
        if region_code:
            parameters["regionCode"] = region_code
        if relevance_language:
            parameters["relevanceLanguage"] = relevance_language
        if content_format == "shorts":
            # The API duration filter is only a candidate set, not proof that a
            # result is published through the Shorts surface.
            parameters["videoDuration"] = "short"
        elif content_format == "live":
            parameters["eventType"] = "completed"
        request = self.service.search().list(**parameters)
        return _execute(request, num_retries=self.num_retries, operation="search.list")

    def list_videos(self, video_ids: tuple[str, ...]) -> dict[str, Any]:
        _validate_ids(video_ids, operation="videos.list")
        request = self.service.videos().list(
            part="snippet,contentDetails,statistics,status,liveStreamingDetails",
            id=",".join(video_ids),
        )
        return _execute(request, num_retries=self.num_retries, operation="videos.list")

    def list_channels(self, channel_ids: tuple[str, ...]) -> dict[str, Any]:
        _validate_ids(channel_ids, operation="channels.list")
        request = self.service.channels().list(
            part="snippet,contentDetails,statistics",
            id=",".join(channel_ids),
        )
        return _execute(request, num_retries=self.num_retries, operation="channels.list")

    def list_playlist_items(
        self,
        playlist_id: str,
        *,
        max_results: int,
        page_token: str | None = None,
    ) -> dict[str, Any]:
        if not playlist_id.strip():
            raise PublicYouTubeApiError("playlistItems.list requires a playlist ID.")
        if not 1 <= max_results <= 50:
            raise PublicYouTubeApiError("playlistItems.list max_results must be between 1 and 50.")
        parameters: dict[str, Any] = {
            "part": "contentDetails,snippet,status",
            "playlistId": playlist_id,
            "maxResults": max_results,
        }
        if page_token:
            parameters["pageToken"] = page_token
        request = self.service.playlistItems().list(**parameters)
        return _execute(request, num_retries=self.num_retries, operation="playlistItems.list")


def build_public_youtube_api(
    api_key: str,
    *,
    num_retries: int = 3,
) -> GooglePublicYouTubeDataApi:
    if not api_key.strip():
        raise PublicYouTubeApiError("youtube.public.api_key is required for a market scan.")
    try:
        from googleapiclient.discovery import build
    except ImportError as exc:  # pragma: no cover - optional dependency boundary
        raise PublicYouTubeApiError(
            "Public YouTube scanning requires: pip install 'obify[youtube]'."
        ) from exc
    try:
        service = build(
            "youtube",
            "v3",
            developerKey=api_key,
            cache_discovery=False,
        )
    except Exception as exc:
        raise PublicYouTubeApiError(
            f"Could not initialize the public YouTube API client: {type(exc).__name__}"
        ) from exc
    return GooglePublicYouTubeDataApi(service, num_retries=num_retries)


def _validate_ids(values: tuple[str, ...], *, operation: str) -> None:
    if not values or len(values) > 50 or any(not value.strip() for value in values):
        raise PublicYouTubeApiError(f"{operation} requires between 1 and 50 non-empty IDs.")


def _execute(request: Any, *, num_retries: int, operation: str) -> dict[str, Any]:
    try:
        payload = request.execute(num_retries=num_retries)
    except Exception as exc:
        status = getattr(getattr(exc, "resp", None), "status", None)
        suffix = f" (HTTP {status})" if status else ""
        raise PublicYouTubeApiError(
            f"Public YouTube {operation} failed{suffix}: {type(exc).__name__}"
        ) from exc
    if not isinstance(payload, dict):
        raise PublicYouTubeApiError(f"Public YouTube {operation} returned a non-object response.")
    return payload
