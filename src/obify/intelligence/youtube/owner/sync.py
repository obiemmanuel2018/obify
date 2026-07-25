from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from obify.domain import VideoPerformanceSnapshot
from obify.intelligence.channel.performance import write_performance_snapshot
from obify.intelligence.shared.io_safety import read_bounded_text
from obify.intelligence.youtube.owner.analytics_api import (
    OWNER_GEOGRAPHY_METRICS,
    OWNER_VIDEO_METRICS,
    OwnerAnalyticsApi,
)
from obify.intelligence.youtube.owner.service import OwnerConnection
from obify.storage import ChannelRef


OWNER_SYNC_SCHEMA_VERSION = 1
OWNER_SYNC_VERSION = "1.0.0"
_REPORT_PAGE_SIZE = 200
_MAX_COUNTRIES = 300


class OwnerAnalyticsSyncError(RuntimeError):
    """Raised when owner analytics cannot be normalized or persisted safely."""


@dataclass(frozen=True)
class OwnerCountryMetric:
    country_code: str
    views: int | None = None
    view_share: float | None = None
    watch_time_hours: float | None = None
    average_view_duration_sec: float | None = None
    average_percentage_viewed: float | None = None


@dataclass(frozen=True)
class OwnerAudienceGeographySnapshot:
    snapshot_id: str
    channel_id: str
    youtube_channel_id: str
    captured_at: str
    start_date: str
    end_date: str
    observation_window: str
    countries: tuple[OwnerCountryMetric, ...]
    source_type: str = "youtube_analytics_api"
    source_artifact_path: str = ""
    schema_version: int = OWNER_SYNC_SCHEMA_VERSION


@dataclass(frozen=True)
class OwnerAnalyticsSyncState:
    channel_id: str
    youtube_channel_id: str
    connection_id: str
    sync_id: str
    synced_at: str
    start_date: str
    end_date: str
    observation_window: str
    video_count: int
    country_count: int
    manifest_path: str
    sync_version: str = OWNER_SYNC_VERSION
    schema_version: int = OWNER_SYNC_SCHEMA_VERSION


@dataclass(frozen=True)
class OwnerAnalyticsSyncOptions:
    lookback_days: int = 90
    reporting_lag_days: int = 2
    max_videos: int = 500
    start_date: str | None = None
    end_date: str | None = None
    refresh: bool = False
    captured_at: str | None = None


@dataclass(frozen=True)
class OwnerAnalyticsSyncResult:
    sync_id: str
    start_date: str
    end_date: str
    observation_window: str
    captured_at: str
    snapshots: tuple[VideoPerformanceSnapshot, ...]
    snapshot_paths: tuple[Path, ...]
    geography: OwnerAudienceGeographySnapshot
    geography_path: Path
    raw_path: Path
    manifest_path: Path
    reused: bool = False


SyncProgress = Callable[[str], None]


def sync_owner_analytics(
    channel: ChannelRef,
    *,
    connection: OwnerConnection,
    api: OwnerAnalyticsApi,
    options: OwnerAnalyticsSyncOptions | None = None,
    today: date | None = None,
    progress: SyncProgress | None = None,
) -> OwnerAnalyticsSyncResult:
    selected = options or OwnerAnalyticsSyncOptions()
    start_date, end_date, observation_window = _resolve_window(
        selected,
        today=today or datetime.now(timezone.utc).date(),
    )
    cached = load_reusable_owner_sync(
        channel,
        connection=connection,
        options=selected,
        today=today,
    )
    if cached is not None:
        _progress(progress, "Reusing today's owner analytics snapshot")
        return cached

    _progress(progress, "Downloading video performance")
    video_payloads, video_rows = _collect_report(
        api,
        channel_id=connection.youtube_channel_id,
        start_date=start_date,
        end_date=end_date,
        dimensions=("video",),
        metrics=OWNER_VIDEO_METRICS,
        sort="-views",
        max_rows=selected.max_videos,
    )
    video_ids = tuple(dict.fromkeys(_text(row.get("video")) for row in video_rows))
    video_ids = tuple(item for item in video_ids if item)

    _progress(progress, f"Loading details for {len(video_ids)} videos")
    detail_payloads = tuple(api.list_videos(chunk) for chunk in _chunks(video_ids, 50))
    details = _video_details(detail_payloads)

    _progress(progress, "Downloading audience geography")
    geography_payloads, geography_rows = _collect_report(
        api,
        channel_id=connection.youtube_channel_id,
        start_date=start_date,
        end_date=end_date,
        dimensions=("country",),
        metrics=OWNER_GEOGRAPHY_METRICS,
        sort="-views",
        max_rows=_MAX_COUNTRIES,
    )

    captured_at = _timestamp(selected.captured_at)
    raw_payload = {
        "schema_version": OWNER_SYNC_SCHEMA_VERSION,
        "sync_version": OWNER_SYNC_VERSION,
        "channel_id": channel.channel_id,
        "youtube_channel_id": connection.youtube_channel_id,
        "captured_at": captured_at,
        "start_date": start_date,
        "end_date": end_date,
        "observation_window": observation_window,
        "video_reports": video_payloads,
        "video_details": detail_payloads,
        "geography_reports": geography_payloads,
    }
    digest = hashlib.sha256(_canonical_json(raw_payload).encode("utf-8")).hexdigest()
    sync_id = f"yt-owner-{_compact_timestamp(captured_at)}-{digest[:12]}"
    raw_path = channel.analytics_api_raw_dir / sync_id / "response.json"
    _write_immutable_json(raw_path, raw_payload)
    source_path = channel.relative_path(raw_path)

    snapshots = tuple(
        _video_snapshot(
            channel,
            connection=connection,
            row=row,
            details=details,
            sync_id=sync_id,
            captured_at=captured_at,
            start_date=start_date,
            end_date=end_date,
            observation_window=observation_window,
            source_path=source_path,
        )
        for row in _deduplicate_rows(video_rows, key="video")
        if _text(row.get("video"))
    )
    snapshot_paths = tuple(write_performance_snapshot(channel, item) for item in snapshots)
    geography = _geography_snapshot(
        channel,
        connection=connection,
        rows=geography_rows,
        sync_id=sync_id,
        captured_at=captured_at,
        start_date=start_date,
        end_date=end_date,
        observation_window=observation_window,
        source_path=source_path,
    )
    geography_path = channel.analytics_api_dir / "geography" / f"{geography.snapshot_id}.json"
    _write_immutable_json(geography_path, asdict(geography))

    manifest_path = channel.analytics_api_dir / "syncs" / f"{sync_id}.json"
    manifest = {
        "schema_version": OWNER_SYNC_SCHEMA_VERSION,
        "sync_version": OWNER_SYNC_VERSION,
        "sync_id": sync_id,
        "channel_id": channel.channel_id,
        "youtube_channel_id": connection.youtube_channel_id,
        "connection_id": connection.connection_id,
        "captured_at": captured_at,
        "start_date": start_date,
        "end_date": end_date,
        "observation_window": observation_window,
        "raw_path": channel.relative_path(raw_path),
        "snapshot_ids": [item.snapshot_id for item in snapshots],
        "snapshot_paths": [channel.relative_path(path) for path in snapshot_paths],
        "geography_snapshot_id": geography.snapshot_id,
        "geography_path": channel.relative_path(geography_path),
        "video_count": len(snapshots),
        "country_count": len(geography.countries),
    }
    _write_immutable_json(manifest_path, manifest)
    state = OwnerAnalyticsSyncState(
        channel_id=channel.channel_id,
        youtube_channel_id=connection.youtube_channel_id,
        connection_id=connection.connection_id,
        sync_id=sync_id,
        synced_at=captured_at,
        start_date=start_date,
        end_date=end_date,
        observation_window=observation_window,
        video_count=len(snapshots),
        country_count=len(geography.countries),
        manifest_path=channel.relative_path(manifest_path),
    )
    _write_json_atomic(channel.youtube_sync_state_path, asdict(state))
    _progress(progress, "Owner analytics snapshot saved")
    return OwnerAnalyticsSyncResult(
        sync_id=sync_id,
        start_date=start_date,
        end_date=end_date,
        observation_window=observation_window,
        captured_at=captured_at,
        snapshots=snapshots,
        snapshot_paths=snapshot_paths,
        geography=geography,
        geography_path=geography_path,
        raw_path=raw_path,
        manifest_path=manifest_path,
    )


def load_reusable_owner_sync(
    channel: ChannelRef,
    *,
    connection: OwnerConnection,
    options: OwnerAnalyticsSyncOptions | None = None,
    today: date | None = None,
) -> OwnerAnalyticsSyncResult | None:
    selected = options or OwnerAnalyticsSyncOptions()
    if selected.refresh:
        return None
    start_date, end_date, observation_window = _resolve_window(
        selected,
        today=today or datetime.now(timezone.utc).date(),
    )
    state = load_owner_sync_state(channel)
    if (
        state is None
        or state.youtube_channel_id != connection.youtube_channel_id
        or state.connection_id != connection.connection_id
        or state.start_date != start_date
        or state.end_date != end_date
        or state.observation_window != observation_window
        or state.sync_version != OWNER_SYNC_VERSION
    ):
        return None
    cached = _load_sync_result(channel, state.manifest_path)
    return _with_reused(cached) if cached is not None else None


def load_owner_sync_state(channel: ChannelRef) -> OwnerAnalyticsSyncState | None:
    path = channel.youtube_sync_state_path
    if not path.exists():
        return None
    try:
        raw = json.loads(read_bounded_text(path))
        if not isinstance(raw, dict):
            raise ValueError("sync state is not a mapping")
        if raw.get("schema_version") != OWNER_SYNC_SCHEMA_VERSION:
            raise ValueError("unsupported schema version")
        return OwnerAnalyticsSyncState(**raw)
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError) as exc:
        raise OwnerAnalyticsSyncError(f"{path}: owner analytics sync state is malformed.") from exc


def load_latest_owner_geography(
    channel: ChannelRef,
) -> OwnerAudienceGeographySnapshot | None:
    """Load geography from the latest complete owner analytics sync."""

    state = load_owner_sync_state(channel)
    if state is None:
        return None
    result = _load_sync_result(channel, state.manifest_path)
    return result.geography if result is not None else None


def _resolve_window(
    options: OwnerAnalyticsSyncOptions,
    *,
    today: date,
) -> tuple[str, str, str]:
    if not 1 <= options.lookback_days <= 3650:
        raise OwnerAnalyticsSyncError("Owner analytics lookback_days must be between 1 and 3650.")
    if not 0 <= options.reporting_lag_days <= 30:
        raise OwnerAnalyticsSyncError(
            "Owner analytics reporting_lag_days must be between 0 and 30."
        )
    if not 1 <= options.max_videos <= 5000:
        raise OwnerAnalyticsSyncError("Owner analytics max_videos must be between 1 and 5000.")
    if bool(options.start_date) != bool(options.end_date):
        raise OwnerAnalyticsSyncError("--start-date and --end-date must be provided together.")

    if options.start_date and options.end_date:
        start = _date(options.start_date, label="start_date")
        end = _date(options.end_date, label="end_date")
        if end > today:
            raise OwnerAnalyticsSyncError("Owner analytics end_date cannot be in the future.")
        if start > end:
            raise OwnerAnalyticsSyncError("Owner analytics start_date must not follow end_date.")
        days = (end - start).days + 1
        if days > 3650:
            raise OwnerAnalyticsSyncError("Owner analytics date windows cannot exceed 3650 days.")
        return start.isoformat(), end.isoformat(), f"custom_{days}_days"

    end = today - timedelta(days=options.reporting_lag_days)
    start = end - timedelta(days=options.lookback_days - 1)
    return start.isoformat(), end.isoformat(), f"rolling_{options.lookback_days}_days"


def _collect_report(
    api: OwnerAnalyticsApi,
    *,
    channel_id: str,
    start_date: str,
    end_date: str,
    dimensions: tuple[str, ...],
    metrics: tuple[str, ...],
    sort: str,
    max_rows: int,
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    payloads: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    start_index = 1
    while len(rows) < max_rows:
        page_size = min(_REPORT_PAGE_SIZE, max_rows - len(rows))
        payload = api.query_report(
            channel_id=channel_id,
            start_date=start_date,
            end_date=end_date,
            dimensions=dimensions,
            metrics=metrics,
            max_results=page_size,
            start_index=start_index,
            sort=sort,
        )
        page_rows = _report_rows(payload)
        payloads.append(payload)
        rows.extend(page_rows)
        if len(page_rows) < page_size:
            break
        start_index += len(page_rows)
    return tuple(payloads), tuple(rows[:max_rows])


def _report_rows(payload: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    headers = payload.get("columnHeaders")
    raw_rows = payload.get("rows") or []
    if not isinstance(headers, list) or not isinstance(raw_rows, list):
        raise OwnerAnalyticsSyncError("YouTube Analytics returned an invalid report table.")
    names = []
    for header in headers:
        if not isinstance(header, dict) or not _text(header.get("name")):
            raise OwnerAnalyticsSyncError("YouTube Analytics returned an invalid report header.")
        names.append(_text(header["name"]))
    rows = []
    for raw in raw_rows:
        if not isinstance(raw, list) or len(raw) != len(names):
            raise OwnerAnalyticsSyncError("YouTube Analytics returned an invalid report row.")
        rows.append(dict(zip(names, raw)))
    return tuple(rows)


def _video_details(payloads: tuple[dict[str, Any], ...]) -> dict[str, dict[str, Any]]:
    details: dict[str, dict[str, Any]] = {}
    for payload in payloads:
        items = payload.get("items") or []
        if not isinstance(items, list):
            raise OwnerAnalyticsSyncError("YouTube Data API returned invalid video details.")
        for item in items:
            if not isinstance(item, dict):
                continue
            video_id = _text(item.get("id"))
            if video_id:
                details[video_id] = item
    return details


def _video_snapshot(
    channel: ChannelRef,
    *,
    connection: OwnerConnection,
    row: dict[str, Any],
    details: dict[str, dict[str, Any]],
    sync_id: str,
    captured_at: str,
    start_date: str,
    end_date: str,
    observation_window: str,
    source_path: str,
) -> VideoPerformanceSnapshot:
    video_id = _text(row.get("video"))
    detail = details.get(video_id, {})
    snippet = detail.get("snippet") if isinstance(detail.get("snippet"), dict) else {}
    content = detail.get("contentDetails") if isinstance(detail.get("contentDetails"), dict) else {}
    views = _integer(row.get("views"))
    watch_minutes = _number(row.get("estimatedMinutesWatched"))
    average_duration = _number(row.get("averageViewDuration"))
    average_percentage = _percentage(row.get("averageViewPercentage"))
    subscribers_gained = _integer(row.get("subscribersGained"))
    metrics = {
        "views": views,
        "watch_time_hours": (round(watch_minutes / 60.0, 6) if watch_minutes is not None else None),
        "average_view_duration_sec": average_duration,
        "average_percentage_viewed": average_percentage,
        "subscribers_gained": subscribers_gained,
    }
    missing = tuple(
        name
        for name, value in (
            ("impressions", None),
            ("impressions_ctr", None),
            *metrics.items(),
        )
        if value is None
    )
    snapshot_id = f"ytapi-{_slug(video_id)[:48]}-{sync_id.removeprefix('yt-owner-')}"
    return VideoPerformanceSnapshot(
        snapshot_id=snapshot_id,
        channel_id=channel.channel_id,
        video_id=video_id,
        title=_text(snippet.get("title")) or video_id,
        published_at=_text(snippet.get("publishedAt")),
        captured_at=captured_at,
        observation_window=observation_window,
        duration_sec=_iso_duration_seconds(_text(content.get("duration"))),
        views=views,
        watch_time_hours=metrics["watch_time_hours"],
        average_view_duration_sec=average_duration,
        average_percentage_viewed=average_percentage,
        subscribers_gained=subscribers_gained,
        source_type="youtube_analytics_api",
        source_artifact_path=source_path,
        completeness="complete" if not missing else "partial",
        missing_metrics=missing,
        metadata={
            "sync_id": sync_id,
            "youtube_channel_id": connection.youtube_channel_id,
            "window_start_date": start_date,
            "window_end_date": end_date,
            "subscribers_lost": _integer(row.get("subscribersLost")),
            "likes": _integer(row.get("likes")),
            "comments": _integer(row.get("comments")),
            "shares": _integer(row.get("shares")),
        },
    )


def _geography_snapshot(
    channel: ChannelRef,
    *,
    connection: OwnerConnection,
    rows: tuple[dict[str, Any], ...],
    sync_id: str,
    captured_at: str,
    start_date: str,
    end_date: str,
    observation_window: str,
    source_path: str,
) -> OwnerAudienceGeographySnapshot:
    total_views = sum(_integer(row.get("views")) or 0 for row in rows)
    countries = tuple(
        OwnerCountryMetric(
            country_code=_text(row.get("country")).upper(),
            views=_integer(row.get("views")),
            view_share=(
                round((_integer(row.get("views")) or 0) / total_views, 6) if total_views else None
            ),
            watch_time_hours=(
                round(minutes / 60.0, 6)
                if (minutes := _number(row.get("estimatedMinutesWatched"))) is not None
                else None
            ),
            average_view_duration_sec=_number(row.get("averageViewDuration")),
            average_percentage_viewed=_percentage(row.get("averageViewPercentage")),
        )
        for row in _deduplicate_rows(rows, key="country")
        if _text(row.get("country"))
    )
    return OwnerAudienceGeographySnapshot(
        snapshot_id=f"ytgeo-{sync_id.removeprefix('yt-owner-')}",
        channel_id=channel.channel_id,
        youtube_channel_id=connection.youtube_channel_id,
        captured_at=captured_at,
        start_date=start_date,
        end_date=end_date,
        observation_window=observation_window,
        countries=countries,
        source_artifact_path=source_path,
    )


def _load_sync_result(
    channel: ChannelRef,
    manifest_relative_path: str,
) -> OwnerAnalyticsSyncResult | None:
    manifest_path = _managed_path(channel, manifest_relative_path)
    if not manifest_path.exists():
        return None
    try:
        raw = json.loads(read_bounded_text(manifest_path))
        if not isinstance(raw, dict) or raw.get("schema_version") != OWNER_SYNC_SCHEMA_VERSION:
            raise ValueError("invalid sync manifest")
        snapshots = []
        paths = []
        for relative in raw.get("snapshot_paths") or []:
            path = _managed_path(channel, relative)
            item = json.loads(read_bounded_text(path))
            item["missing_metrics"] = tuple(item.get("missing_metrics") or ())
            snapshots.append(VideoPerformanceSnapshot(**item))
            paths.append(path)
        geography_path = _managed_path(channel, _required_text(raw, "geography_path"))
        geography_raw = json.loads(read_bounded_text(geography_path))
        geography_raw["countries"] = tuple(
            OwnerCountryMetric(**item) for item in geography_raw.get("countries") or ()
        )
        geography = OwnerAudienceGeographySnapshot(**geography_raw)
        return OwnerAnalyticsSyncResult(
            sync_id=_required_text(raw, "sync_id"),
            start_date=_required_text(raw, "start_date"),
            end_date=_required_text(raw, "end_date"),
            observation_window=_required_text(raw, "observation_window"),
            captured_at=_required_text(raw, "captured_at"),
            snapshots=tuple(snapshots),
            snapshot_paths=tuple(paths),
            geography=geography,
            geography_path=geography_path,
            raw_path=_managed_path(channel, _required_text(raw, "raw_path")),
            manifest_path=manifest_path,
        )
    except (
        OSError,
        UnicodeError,
        json.JSONDecodeError,
        TypeError,
        ValueError,
        KeyError,
    ) as exc:
        raise OwnerAnalyticsSyncError(
            f"{manifest_path}: owner analytics sync manifest is malformed."
        ) from exc


def _with_reused(result: OwnerAnalyticsSyncResult) -> OwnerAnalyticsSyncResult:
    return OwnerAnalyticsSyncResult(
        sync_id=result.sync_id,
        start_date=result.start_date,
        end_date=result.end_date,
        observation_window=result.observation_window,
        captured_at=result.captured_at,
        snapshots=result.snapshots,
        snapshot_paths=result.snapshot_paths,
        geography=result.geography,
        geography_path=result.geography_path,
        raw_path=result.raw_path,
        manifest_path=result.manifest_path,
        reused=True,
    )


def _deduplicate_rows(
    rows: tuple[dict[str, Any], ...],
    *,
    key: str,
) -> tuple[dict[str, Any], ...]:
    deduplicated: dict[str, dict[str, Any]] = {}
    for row in rows:
        value = _text(row.get(key))
        if value and value not in deduplicated:
            deduplicated[value] = row
    return tuple(deduplicated.values())


def _chunks(values: tuple[str, ...], size: int) -> tuple[tuple[str, ...], ...]:
    return tuple(values[index : index + size] for index in range(0, len(values), size))


def _managed_path(channel: ChannelRef, relative_path: str) -> Path:
    relative = Path(relative_path)
    if relative.is_absolute():
        raise OwnerAnalyticsSyncError("Owner analytics manifest path must be channel-relative.")
    root = channel.root.resolve()
    path = (root / relative).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise OwnerAnalyticsSyncError(
            "Owner analytics manifest path escapes the channel workspace."
        ) from exc
    return path


def _required_text(value: dict[str, Any], key: str) -> str:
    text = _text(value.get(key))
    if not text:
        raise ValueError(f"{key} must be text")
    return text


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise OwnerAnalyticsSyncError(f"Invalid owner analytics number: {value!r}.") from exc


def _integer(value: Any) -> int | None:
    number = _number(value)
    return int(round(number)) if number is not None else None


def _percentage(value: Any) -> float | None:
    number = _number(value)
    if number is None:
        return None
    return round(max(0.0, min(1.0, number / 100.0)), 6)


def _text(value: Any) -> str:
    return str(value or "").strip()


def _iso_duration_seconds(value: str) -> float | None:
    if not value:
        return None
    match = re.fullmatch(
        r"P(?:(?P<days>\d+)D)?T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?"
        r"(?:(?P<seconds>\d+(?:\.\d+)?)S)?",
        value,
    )
    if match is None:
        return None
    return (
        float(match.group("days") or 0) * 86400
        + float(match.group("hours") or 0) * 3600
        + float(match.group("minutes") or 0) * 60
        + float(match.group("seconds") or 0)
    )


def _date(value: str, *, label: str) -> date:
    try:
        return date.fromisoformat(value.strip())
    except (AttributeError, ValueError) as exc:
        raise OwnerAnalyticsSyncError(f"{label} must use YYYY-MM-DD.") from exc


def _timestamp(value: str | None) -> str:
    if value is None:
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise OwnerAnalyticsSyncError("captured_at must be an ISO 8601 timestamp.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _compact_timestamp(value: str) -> str:
    return re.sub(r"[^0-9]+", "", value)[:14] + "z"


def _slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", value.strip()).strip("-._").lower()


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _write_immutable_json(path: Path, payload: Any) -> None:
    normalized = json.loads(json.dumps(payload, ensure_ascii=True))
    if path.exists():
        try:
            existing = json.loads(read_bounded_text(path))
        except (json.JSONDecodeError, ValueError) as exc:
            raise OwnerAnalyticsSyncError(
                f"{path}: existing analytics artifact is malformed."
            ) from exc
        if existing != normalized:
            raise OwnerAnalyticsSyncError(f"Immutable owner analytics collision at {path}.")
        return
    _write_json_atomic(path, normalized)


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _progress(callback: SyncProgress | None, message: str) -> None:
    if callback is not None:
        callback(message)
