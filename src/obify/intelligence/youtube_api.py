from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


class YouTubeApiError(RuntimeError):
    """Raised when an authorized YouTube API request fails."""


class YouTubeDataApi(Protocol):
    def get_my_channel(self) -> dict[str, Any]: ...

    def list_uploads(
        self, playlist_id: str, *, page_token: str | None = None
    ) -> dict[str, Any]: ...

    def list_videos(self, video_ids: tuple[str, ...]) -> dict[str, Any]: ...


class YouTubeAnalyticsApi(Protocol):
    def query_video_metrics(
        self,
        *,
        start_date: str,
        end_date: str,
        start_index: int = 1,
        max_results: int = 200,
    ) -> dict[str, Any]: ...

    def query_traffic_sources(
        self,
        video_ids: tuple[str, ...],
        *,
        start_date: str,
        end_date: str,
        start_index: int = 1,
        max_results: int = 200,
    ) -> dict[str, Any]: ...


@dataclass(frozen=True)
class GoogleYouTubeClients:
    data: YouTubeDataApi
    analytics: YouTubeAnalyticsApi


class GoogleYouTubeDataApi:
    def __init__(self, service: Any, *, num_retries: int = 3) -> None:
        self.service = service
        self.num_retries = max(0, num_retries)

    def get_my_channel(self) -> dict[str, Any]:
        request = self.service.channels().list(
            part="snippet,contentDetails,statistics",
            mine=True,
        )
        return _execute(request, num_retries=self.num_retries, operation="channels.list")

    def list_uploads(self, playlist_id: str, *, page_token: str | None = None) -> dict[str, Any]:
        parameters: dict[str, Any] = {
            "part": "contentDetails,snippet,status",
            "playlistId": playlist_id,
            "maxResults": 50,
        }
        if page_token:
            parameters["pageToken"] = page_token
        request = self.service.playlistItems().list(**parameters)
        return _execute(request, num_retries=self.num_retries, operation="playlistItems.list")

    def list_videos(self, video_ids: tuple[str, ...]) -> dict[str, Any]:
        if not video_ids or len(video_ids) > 50:
            raise YouTubeApiError("videos.list requires between 1 and 50 video IDs.")
        request = self.service.videos().list(
            part="snippet,contentDetails,statistics,status",
            id=",".join(video_ids),
        )
        return _execute(request, num_retries=self.num_retries, operation="videos.list")


class GoogleYouTubeAnalyticsApi:
    VIDEO_METRICS = (
        "views",
        "estimatedMinutesWatched",
        "averageViewDuration",
        "averageViewPercentage",
        "subscribersGained",
        "subscribersLost",
    )

    def __init__(self, service: Any, *, num_retries: int = 3) -> None:
        self.service = service
        self.num_retries = max(0, num_retries)

    def query_video_metrics(
        self,
        *,
        start_date: str,
        end_date: str,
        start_index: int = 1,
        max_results: int = 200,
    ) -> dict[str, Any]:
        request = self.service.reports().query(
            ids="channel==MINE",
            startDate=start_date,
            endDate=end_date,
            metrics=",".join(self.VIDEO_METRICS),
            dimensions="video",
            sort="-views",
            startIndex=start_index,
            maxResults=max_results,
        )
        return _execute(request, num_retries=self.num_retries, operation="reports.query(video)")

    def query_traffic_sources(
        self,
        video_ids: tuple[str, ...],
        *,
        start_date: str,
        end_date: str,
        start_index: int = 1,
        max_results: int = 200,
    ) -> dict[str, Any]:
        if not video_ids or len(video_ids) > 10:
            raise YouTubeApiError("Traffic-source reports require between 1 and 10 video IDs.")
        request = self.service.reports().query(
            ids="channel==MINE",
            startDate=start_date,
            endDate=end_date,
            metrics="views,estimatedMinutesWatched",
            dimensions="video,insightTrafficSourceType",
            filters="video==" + ",".join(video_ids),
            sort="-views",
            startIndex=start_index,
            maxResults=max_results,
        )
        return _execute(request, num_retries=self.num_retries, operation="reports.query(traffic)")


def build_google_youtube_clients(
    credentials: Any,
    *,
    num_retries: int = 3,
) -> GoogleYouTubeClients:
    try:
        from googleapiclient.discovery import build
    except ImportError as exc:  # pragma: no cover - dependency boundary
        raise YouTubeApiError(
            "YouTube API sync requires the optional dependency set: pip install 'obify[youtube]'."
        ) from exc
    try:
        data_service = build(
            "youtube",
            "v3",
            credentials=credentials,
            cache_discovery=False,
        )
        analytics_service = build(
            "youtubeAnalytics",
            "v2",
            credentials=credentials,
            cache_discovery=False,
        )
    except Exception as exc:
        raise YouTubeApiError(
            f"Could not initialize YouTube API clients: {type(exc).__name__}"
        ) from exc
    return GoogleYouTubeClients(
        data=GoogleYouTubeDataApi(data_service, num_retries=num_retries),
        analytics=GoogleYouTubeAnalyticsApi(analytics_service, num_retries=num_retries),
    )


def _execute(request: Any, *, num_retries: int, operation: str) -> dict[str, Any]:
    try:
        payload = request.execute(num_retries=num_retries)
    except Exception as exc:
        status = getattr(getattr(exc, "resp", None), "status", None)
        suffix = f" (HTTP {status})" if status else ""
        raise YouTubeApiError(f"YouTube {operation} failed{suffix}: {type(exc).__name__}") from exc
    if not isinstance(payload, dict):
        raise YouTubeApiError(f"YouTube {operation} returned a non-object response.")
    return payload
