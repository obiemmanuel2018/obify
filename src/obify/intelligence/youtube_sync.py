from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from obify.domain import VideoPerformanceSnapshot
from obify.intelligence.performance import (
    load_performance_snapshots,
    write_performance_snapshot,
)
from obify.intelligence.youtube_api import YouTubeAnalyticsApi, YouTubeApiError, YouTubeDataApi
from obify.storage import ChannelRef


class YouTubeSyncError(RuntimeError):
    """Raised when an explicit YouTube synchronization cannot complete."""


class YouTubeQuotaExceeded(YouTubeSyncError):
    """Raised before a request would exceed the configured local quota budget."""


@dataclass(frozen=True)
class YouTubeSyncOptions:
    start_date: str
    end_date: str
    captured_at: str = ""
    lookback_days: int = 7
    quota_limit: int = 1_000
    max_playlist_pages: int = 200
    include_traffic_sources: bool = True
    force_full: bool = False


@dataclass(frozen=True)
class YouTubeQuotaUsage:
    date: str
    data_api_units: int = 0
    analytics_requests: int = 0
    data_api_limit: int = 1_000
    operations: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class YouTubeSyncResult:
    channel_id: str
    youtube_channel_id: str
    sync_id: str
    captured_at: str
    start_date: str
    end_date: str
    discovered_video_count: int
    normalized_snapshot_count: int
    new_snapshot_count: int
    snapshots: tuple[VideoPerformanceSnapshot, ...]
    raw_artifact_path: Path
    sync_state_path: Path
    quota: YouTubeQuotaUsage
    warnings: tuple[str, ...] = ()


class _QuotaLedger:
    def __init__(self, channel: ChannelRef, *, day: str, limit: int) -> None:
        self.channel = channel
        self.path = channel.analytics_api_quota_dir / f"{day}.json"
        self.day = day
        self.limit = limit
        self.data_units = 0
        self.analytics_requests = 0
        self.operations: dict[str, int] = {}
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
                self.data_units = int(raw.get("data_api_units") or 0)
                self.analytics_requests = int(raw.get("analytics_requests") or 0)
                self.operations = {
                    str(key): int(value) for key, value in (raw.get("operations") or {}).items()
                }
            except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
                raise YouTubeSyncError(f"Could not read quota ledger {self.path}: {exc}") from exc

    def data(self, operation: str, units: int = 1) -> None:
        if self.data_units + units > self.limit:
            raise YouTubeQuotaExceeded(
                f"Local YouTube Data API budget would exceed {self.limit} units for {self.day}."
            )
        self.data_units += units
        self.operations[operation] = self.operations.get(operation, 0) + units
        self._persist()

    def analytics(self, operation: str) -> None:
        self.analytics_requests += 1
        self.operations[operation] = self.operations.get(operation, 0) + 1
        self._persist()

    def usage(self) -> YouTubeQuotaUsage:
        return YouTubeQuotaUsage(
            date=self.day,
            data_api_units=self.data_units,
            analytics_requests=self.analytics_requests,
            data_api_limit=self.limit,
            operations=dict(sorted(self.operations.items())),
        )

    def _persist(self) -> None:
        _write_json_atomic(self.path, asdict(self.usage()))


def sync_youtube_channel(
    channel: ChannelRef,
    *,
    data_api: YouTubeDataApi,
    analytics_api: YouTubeAnalyticsApi,
    options: YouTubeSyncOptions,
) -> YouTubeSyncResult:
    start, end = _date_range(options.start_date, options.end_date)
    captured = _timestamp(options.captured_at)
    ledger = _QuotaLedger(
        channel,
        day=captured[:10],
        limit=max(1, options.quota_limit),
    )
    state = _load_sync_state(channel)
    try:
        ledger.data("channels.list")
        channel_payload = data_api.get_my_channel()
        remote_channel, uploads_playlist = _remote_channel(channel_payload)
        upload_items, playlist_pages = _collect_uploads(
            data_api,
            ledger,
            uploads_playlist,
            state={} if options.force_full else state,
            lookback_days=max(0, options.lookback_days),
            max_pages=max(1, options.max_playlist_pages),
        )
        video_ids = tuple(dict.fromkeys(item["video_id"] for item in upload_items))
        video_payloads = []
        for chunk in _chunks(video_ids, 50):
            ledger.data("videos.list")
            video_payloads.append(data_api.list_videos(chunk))
        analytics_pages = _collect_video_analytics(
            analytics_api,
            ledger,
            start_date=start.isoformat(),
            end_date=end.isoformat(),
        )
        traffic_pages = (
            _collect_traffic_analytics(
                analytics_api,
                ledger,
                video_ids,
                start_date=start.isoformat(),
                end_date=end.isoformat(),
            )
            if options.include_traffic_sources and video_ids
            else []
        )
    except (YouTubeApiError, YouTubeQuotaExceeded):
        raise
    except Exception as exc:
        raise YouTubeSyncError(f"Unexpected YouTube sync failure: {type(exc).__name__}") from exc

    raw = {
        "schema_version": 1,
        "channel": channel_payload,
        "playlist_pages": playlist_pages,
        "video_pages": video_payloads,
        "analytics_pages": analytics_pages,
        "traffic_pages": traffic_pages,
        "request": {
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "lookback_days": options.lookback_days,
            "include_traffic_sources": options.include_traffic_sources,
            "force_full": options.force_full,
        },
    }
    sync_hash = hashlib.sha256(
        json.dumps(raw, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    sync_id = f"youtube-sync-{sync_hash[:16]}"
    raw_dir = channel.analytics_api_raw_dir / sync_id
    raw_path = raw_dir / "response.json"
    if not raw_path.exists():
        _write_json_atomic(raw_path, raw)

    video_resources = {
        str(item.get("id")): item
        for page in video_payloads
        for item in page.get("items") or ()
        if isinstance(item, dict) and item.get("id")
    }
    analytics_rows = _report_rows(analytics_pages, key="video")
    traffic = _traffic_shares(traffic_pages)
    existing = {item.snapshot_id: item for item in load_performance_snapshots(channel)}
    snapshots = []
    new_count = 0
    warnings = []
    for video_id in video_ids:
        resource = video_resources.get(video_id, {})
        metrics = analytics_rows.get(video_id, {})
        snapshot_id = _snapshot_id(
            video_id,
            resource=resource,
            metrics=metrics,
            traffic=traffic.get(video_id, {}),
            start_date=start.isoformat(),
            end_date=end.isoformat(),
        )
        if snapshot_id in existing:
            snapshots.append(existing[snapshot_id])
            continue
        snapshot = _normalized_snapshot(
            channel,
            video_id,
            snapshot_id=snapshot_id,
            resource=resource,
            metrics=metrics,
            traffic_sources=traffic.get(video_id, {}),
            captured_at=captured,
            start_date=start.isoformat(),
            end_date=end.isoformat(),
            raw_path=channel.relative_path(raw_path),
            sync_id=sync_id,
        )
        write_performance_snapshot(channel, snapshot)
        snapshots.append(snapshot)
        new_count += 1
        if not metrics:
            warnings.append(
                f"Analytics returned no row for video {video_id}; metrics remain unknown."
            )

    latest_published = max(
        (item.get("published_at") or "" for item in upload_items),
        default=str(state.get("latest_published_at") or ""),
    )
    sync_state = {
        "schema_version": 1,
        "channel_id": channel.channel_id,
        "youtube_channel_id": remote_channel,
        "uploads_playlist_id": uploads_playlist,
        "last_successful_sync_at": captured,
        "latest_published_at": latest_published,
        "last_sync_id": sync_id,
        "last_start_date": start.isoformat(),
        "last_end_date": end.isoformat(),
        "known_video_ids": sorted(set(state.get("known_video_ids") or ()) | set(video_ids)),
    }
    _write_json_atomic(channel.youtube_sync_state_path, sync_state)
    return YouTubeSyncResult(
        channel_id=channel.channel_id,
        youtube_channel_id=remote_channel,
        sync_id=sync_id,
        captured_at=captured,
        start_date=start.isoformat(),
        end_date=end.isoformat(),
        discovered_video_count=len(video_ids),
        normalized_snapshot_count=len(snapshots),
        new_snapshot_count=new_count,
        snapshots=tuple(snapshots),
        raw_artifact_path=raw_path,
        sync_state_path=channel.youtube_sync_state_path,
        quota=ledger.usage(),
        warnings=tuple(warnings),
    )


def _collect_uploads(
    api: YouTubeDataApi,
    ledger: _QuotaLedger,
    playlist_id: str,
    *,
    state: dict[str, Any],
    lookback_days: int,
    max_pages: int,
) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    cursor = _optional_datetime(state.get("latest_published_at"))
    cutoff = cursor - timedelta(days=lookback_days) if cursor else None
    items: list[dict[str, str]] = []
    pages = []
    page_token: str | None = None
    for _ in range(max_pages):
        ledger.data("playlistItems.list")
        page = api.list_uploads(playlist_id, page_token=page_token)
        pages.append(page)
        reached_cutoff = False
        for raw in page.get("items") or ():
            if not isinstance(raw, dict):
                continue
            details = (
                raw.get("contentDetails") if isinstance(raw.get("contentDetails"), dict) else {}
            )
            snippet = raw.get("snippet") if isinstance(raw.get("snippet"), dict) else {}
            resource = (
                snippet.get("resourceId") if isinstance(snippet.get("resourceId"), dict) else {}
            )
            video_id = str(details.get("videoId") or resource.get("videoId") or "").strip()
            published_at = str(
                details.get("videoPublishedAt") or snippet.get("publishedAt") or ""
            ).strip()
            published = _optional_datetime(published_at)
            if cutoff is not None and published is not None and published < cutoff:
                reached_cutoff = True
                continue
            if video_id:
                items.append({"video_id": video_id, "published_at": published_at})
        page_token = str(page.get("nextPageToken") or "").strip() or None
        if reached_cutoff or not page_token:
            return items, pages
    if page_token:
        raise YouTubeSyncError(f"Upload playlist exceeded max_playlist_pages={max_pages}.")
    return items, pages


def _collect_video_analytics(
    api: YouTubeAnalyticsApi,
    ledger: _QuotaLedger,
    *,
    start_date: str,
    end_date: str,
) -> list[dict[str, Any]]:
    pages = []
    start_index = 1
    while True:
        ledger.analytics("reports.query.video")
        page = api.query_video_metrics(
            start_date=start_date,
            end_date=end_date,
            start_index=start_index,
            max_results=200,
        )
        pages.append(page)
        rows = page.get("rows") or ()
        if len(rows) < 200:
            return pages
        start_index += len(rows)


def _collect_traffic_analytics(
    api: YouTubeAnalyticsApi,
    ledger: _QuotaLedger,
    video_ids: tuple[str, ...],
    *,
    start_date: str,
    end_date: str,
) -> list[dict[str, Any]]:
    pages = []
    for chunk in _chunks(video_ids, 10):
        start_index = 1
        while True:
            ledger.analytics("reports.query.traffic")
            page = api.query_traffic_sources(
                chunk,
                start_date=start_date,
                end_date=end_date,
                start_index=start_index,
                max_results=200,
            )
            pages.append(page)
            rows = page.get("rows") or ()
            if len(rows) < 200:
                break
            start_index += len(rows)
    return pages


def _remote_channel(payload: dict[str, Any]) -> tuple[str, str]:
    items = payload.get("items") or ()
    if len(items) != 1 or not isinstance(items[0], dict):
        raise YouTubeSyncError("Authenticated account must resolve to exactly one YouTube channel.")
    item = items[0]
    details = item.get("contentDetails") if isinstance(item.get("contentDetails"), dict) else {}
    playlists = (
        details.get("relatedPlaylists") if isinstance(details.get("relatedPlaylists"), dict) else {}
    )
    channel_id = str(item.get("id") or "").strip()
    uploads = str(playlists.get("uploads") or "").strip()
    if not channel_id or not uploads:
        raise YouTubeSyncError("Authenticated channel response is missing its uploads playlist.")
    return channel_id, uploads


def _report_rows(pages: list[dict[str, Any]], *, key: str) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for page in pages:
        headers = [
            str(item.get("name"))
            for item in page.get("columnHeaders") or ()
            if isinstance(item, dict)
        ]
        if key not in headers:
            continue
        for row in page.get("rows") or ():
            if not isinstance(row, list) or len(row) != len(headers):
                continue
            values = dict(zip(headers, row, strict=True))
            result[str(values[key])] = values
    return result


def _traffic_shares(pages: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    raw: dict[str, dict[str, float]] = {}
    for page in pages:
        headers = [
            str(item.get("name"))
            for item in page.get("columnHeaders") or ()
            if isinstance(item, dict)
        ]
        if not {"video", "insightTrafficSourceType", "views"}.issubset(headers):
            continue
        for row in page.get("rows") or ():
            if not isinstance(row, list) or len(row) != len(headers):
                continue
            values = dict(zip(headers, row, strict=True))
            video_id = str(values["video"])
            source = str(values["insightTrafficSourceType"])
            raw.setdefault(video_id, {})[source] = float(values["views"] or 0)
    result = {}
    for video_id, sources in raw.items():
        total = sum(sources.values())
        result[video_id] = {
            source: round(views / total, 6) if total else 0.0 for source, views in sources.items()
        }
    return result


def _normalized_snapshot(
    channel: ChannelRef,
    video_id: str,
    *,
    snapshot_id: str,
    resource: dict[str, Any],
    metrics: dict[str, Any],
    traffic_sources: dict[str, float],
    captured_at: str,
    start_date: str,
    end_date: str,
    raw_path: str,
    sync_id: str,
) -> VideoPerformanceSnapshot:
    snippet = resource.get("snippet") if isinstance(resource.get("snippet"), dict) else {}
    details = (
        resource.get("contentDetails") if isinstance(resource.get("contentDetails"), dict) else {}
    )
    values = {
        "views": _integer(metrics.get("views")),
        "watch_time_hours": _divide(_number(metrics.get("estimatedMinutesWatched")), 60),
        "average_view_duration_sec": _number(metrics.get("averageViewDuration")),
        "average_percentage_viewed": _divide(_number(metrics.get("averageViewPercentage")), 100),
        "subscribers_gained": _integer(metrics.get("subscribersGained")),
    }
    expected = ("impressions", "impressions_ctr", *values)
    missing = tuple(
        name
        for name in expected
        if name in {"impressions", "impressions_ctr"} or values[name] is None
    )
    return VideoPerformanceSnapshot(
        snapshot_id=snapshot_id,
        channel_id=channel.channel_id,
        video_id=video_id,
        title=str(snippet.get("title") or ""),
        published_at=str(snippet.get("publishedAt") or ""),
        captured_at=captured_at,
        observation_window=f"api:{start_date}:{end_date}",
        duration_sec=_iso8601_duration(str(details.get("duration") or "")),
        traffic_sources=traffic_sources,
        source_type="youtube_api",
        source_artifact_path=raw_path,
        completeness="complete" if not missing else "partial",
        missing_metrics=missing,
        metadata={
            "sync_id": sync_id,
            "analytics_start_date": start_date,
            "analytics_end_date": end_date,
            "impressions_availability": "not_exposed_by_analytics_query",
            "subscribers_lost": _integer(metrics.get("subscribersLost")),
        },
        **values,
    )


def _snapshot_id(
    video_id: str,
    *,
    resource: dict[str, Any],
    metrics: dict[str, Any],
    traffic: dict[str, float],
    start_date: str,
    end_date: str,
) -> str:
    payload = {
        "video_id": video_id,
        "resource": resource,
        "metrics": metrics,
        "traffic": traffic,
        "start_date": start_date,
        "end_date": end_date,
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()[:16]
    return f"ytapi-{_slug(video_id)[:48]}-{digest}"


def _load_sync_state(channel: ChannelRef) -> dict[str, Any]:
    path = channel.youtube_sync_state_path
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise YouTubeSyncError(f"Could not read YouTube sync state {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise YouTubeSyncError(f"YouTube sync state {path} must be a JSON object.")
    return value


def _date_range(start_date: str, end_date: str) -> tuple[date, date]:
    try:
        start = date.fromisoformat(start_date)
        end = date.fromisoformat(end_date)
    except ValueError as exc:
        raise YouTubeSyncError("YouTube analytics dates must use YYYY-MM-DD.") from exc
    if end < start:
        raise YouTubeSyncError("YouTube analytics end_date must not precede start_date.")
    return start, end


def _timestamp(value: str) -> str:
    if not value:
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise YouTubeSyncError("captured_at must be an ISO 8601 timestamp.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _optional_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _iso8601_duration(value: str) -> float | None:
    match = re.fullmatch(
        r"P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+(?:\.\d+)?)S)?)?",
        value,
    )
    if not match:
        return None
    return (
        float(match.group("days") or 0) * 86400
        + float(match.group("hours") or 0) * 3600
        + float(match.group("minutes") or 0) * 60
        + float(match.group("seconds") or 0)
    )


def _number(value: Any) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    return float(value)


def _integer(value: Any) -> int | None:
    number = _number(value)
    return int(round(number)) if number is not None else None


def _divide(value: float | None, divisor: float) -> float | None:
    return value / divisor if value is not None else None


def _chunks(values: tuple[str, ...], size: int) -> tuple[tuple[str, ...], ...]:
    return tuple(values[index : index + size] for index in range(0, len(values), size))


def _slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", value.strip()).strip("-._").lower()


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)
