from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any

from obify.domain import PerformanceBaseline, VideoPerformanceSnapshot
from obify.intelligence.shared.io_safety import (
    MAX_PERFORMANCE_SNAPSHOTS,
    IntelligenceResourceLimitError,
    read_bounded_text,
)
from obify.storage import ChannelRef


class YouTubeCsvImportError(ValueError):
    """Raised when a YouTube Studio CSV cannot be normalized safely."""


@dataclass(frozen=True)
class YouTubeCsvImportResult:
    source_sha256: str
    raw_import_path: Path
    manifest_path: Path
    snapshots: tuple[VideoPerformanceSnapshot, ...]
    snapshot_paths: tuple[Path, ...]
    reused: bool = False


ALIASES: dict[str, tuple[str, ...]] = {
    "video_id": ("video id", "video", "content", "content id"),
    "title": ("video title", "title"),
    "published_at": ("video publish time", "publish time", "published at", "date published"),
    "duration": ("duration", "video duration"),
    "impressions": ("impressions",),
    "ctr": ("impressions click through rate", "impressions ctr", "click through rate"),
    "views": ("views",),
    "watch_time": ("watch time hours", "watch time"),
    "average_view_duration": ("average view duration", "avg view duration"),
    "average_percentage_viewed": ("average percentage viewed", "average viewed"),
    "subscribers": ("subscribers", "subscribers gained"),
    "unique_viewers": ("unique viewers",),
    "new_viewers": ("new viewers",),
    "returning_viewers": ("returning viewers",),
    "observation_window": ("observation window", "date range", "period"),
}


def import_youtube_studio_csv(
    channel: ChannelRef,
    source_file: Path,
    *,
    captured_at: str | None = None,
    observation_window: str | None = None,
) -> YouTubeCsvImportResult:
    source_file = Path(source_file)
    try:
        source = source_file.read_bytes()
        text = source.decode("utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise YouTubeCsvImportError(f"Could not read {source_file}: {exc}") from exc
    digest = hashlib.sha256(source).hexdigest()
    captured = _timestamp(captured_at)
    channel.analytics_imports_dir.mkdir(parents=True, exist_ok=True)
    raw_path = channel.analytics_imports_dir / f"youtube-studio-{digest[:16]}.csv"
    manifest_path = raw_path.with_suffix(".json")
    reused = raw_path.exists()
    stored_window: str | None = None
    if reused and manifest_path.exists():
        try:
            prior_manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise YouTubeCsvImportError(
                f"Could not read import manifest {manifest_path}: {exc}"
            ) from exc
        if isinstance(prior_manifest, dict):
            captured = str(prior_manifest.get("captured_at") or captured)
            stored_window = str(prior_manifest.get("observation_window") or "").strip() or None
    if observation_window and stored_window and observation_window != stored_window:
        raise YouTubeCsvImportError(
            "This CSV was already normalized with observation window "
            f"{stored_window!r}, not {observation_window!r}."
        )
    effective_window = observation_window or stored_window
    if not reused:
        raw_path.write_bytes(source)

    rows = _read_rows(text, source_file)
    snapshots = tuple(
        _snapshot_from_row(
            channel,
            row,
            row_number=index + 2,
            digest=digest,
            captured_at=captured,
            source_path=channel.relative_path(raw_path),
            observation_window=effective_window,
        )
        for index, row in enumerate(rows)
        if _row_has_video(row)
    )
    if not snapshots:
        raise YouTubeCsvImportError(
            f"{source_file} contains no video rows with a video ID/content ID or title."
        )
    paths = tuple(write_performance_snapshot(channel, snapshot) for snapshot in snapshots)
    manifest = {
        "schema_version": 1,
        "channel_id": channel.channel_id,
        "source_sha256": digest,
        "source_filename": source_file.name,
        "captured_at": captured,
        "observation_window": effective_window,
        "raw_import_path": channel.relative_path(raw_path),
        "snapshot_ids": [item.snapshot_id for item in snapshots],
        "snapshot_paths": [channel.relative_path(path) for path in paths],
        "row_count": len(snapshots),
    }
    if not manifest_path.exists():
        _write_json_atomic(manifest_path, manifest)
    return YouTubeCsvImportResult(
        source_sha256=digest,
        raw_import_path=raw_path,
        manifest_path=manifest_path,
        snapshots=snapshots,
        snapshot_paths=paths,
        reused=reused,
    )


def load_performance_snapshots(channel: ChannelRef) -> tuple[VideoPerformanceSnapshot, ...]:
    if not channel.analytics_snapshots_dir.exists():
        return ()
    snapshots = []
    for index, path in enumerate(
        sorted(channel.analytics_snapshots_dir.rglob("*.json")),
        start=1,
    ):
        if index > MAX_PERFORMANCE_SNAPSHOTS:
            raise YouTubeCsvImportError(
                f"Performance snapshot count exceeds limit {MAX_PERFORMANCE_SNAPSHOTS}."
            )
        try:
            raw = json.loads(read_bounded_text(path))
            if not isinstance(raw, dict):
                raise ValueError("snapshot is not a mapping")
            raw["missing_metrics"] = tuple(raw.get("missing_metrics") or ())
            snapshots.append(VideoPerformanceSnapshot(**raw))
        except (
            IntelligenceResourceLimitError,
            json.JSONDecodeError,
            TypeError,
            ValueError,
        ) as exc:
            raise YouTubeCsvImportError(
                f"Could not load normalized snapshot {path}: {exc}"
            ) from exc
    return tuple(snapshots)


def latest_video_snapshot(
    channel: ChannelRef,
    video_id: str,
    *,
    snapshot_id: str | None = None,
) -> VideoPerformanceSnapshot:
    matches = tuple(
        item
        for item in load_performance_snapshots(channel)
        if item.video_id == video_id and (snapshot_id is None or item.snapshot_id == snapshot_id)
    )
    if not matches:
        suffix = f" snapshot {snapshot_id!r}" if snapshot_id else ""
        raise YouTubeCsvImportError(
            f"No imported performance{suffix} exists for video {video_id!r}."
        )
    return max(matches, key=lambda item: (item.captured_at, item.snapshot_id))


def build_performance_baseline(
    snapshots: tuple[VideoPerformanceSnapshot, ...],
    *,
    target: VideoPerformanceSnapshot,
) -> PerformanceBaseline | None:
    comparable = tuple(
        item
        for item in snapshots
        if item.video_id != target.video_id
        and item.observation_window == target.observation_window
        and item.observation_window != "unknown"
    )
    if not comparable:
        return None
    metric_names = (
        "impressions_ctr",
        "views",
        "watch_time_hours",
        "average_view_duration_sec",
        "average_percentage_viewed",
        "subscribers_gained",
    )
    metrics = {
        name: float(median(values))
        for name in metric_names
        if (
            values := [
                getattr(item, name) for item in comparable if getattr(item, name) is not None
            ]
        )
    }
    return PerformanceBaseline(
        observation_window=target.observation_window,
        sample_size=len(comparable),
        metrics=metrics,
        video_ids=tuple(sorted({item.video_id for item in comparable})),
    )


def _read_rows(text: str, path: Path) -> tuple[dict[str, str], ...]:
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    if not reader.fieldnames:
        raise YouTubeCsvImportError(f"{path} has no CSV header.")
    return tuple(
        {
            _normalize_header(key): (value or "").strip()
            for key, value in row.items()
            if key is not None
        }
        for row in reader
    )


def _snapshot_from_row(
    channel: ChannelRef,
    row: dict[str, str],
    *,
    row_number: int,
    digest: str,
    captured_at: str,
    source_path: str,
    observation_window: str | None,
) -> VideoPerformanceSnapshot:
    title = _value(row, "title")
    raw_video_id = _value(row, "video_id")
    video_id = raw_video_id or _slug(title)
    if not video_id:
        raise YouTubeCsvImportError(f"CSV row {row_number} has neither a video ID nor title.")
    snapshot_id = f"ytcsv-{_slug(video_id)[:48]}-{digest[:12]}-r{row_number}"
    metrics: dict[str, Any] = {
        "duration_sec": _duration(_value(row, "duration")),
        "impressions": _integer(_value(row, "impressions")),
        "impressions_ctr": _percent(_value(row, "ctr")),
        "views": _integer(_value(row, "views")),
        "watch_time_hours": _number(_value(row, "watch_time")),
        "average_view_duration_sec": _duration(_value(row, "average_view_duration")),
        "average_percentage_viewed": _percent(_value(row, "average_percentage_viewed")),
        "subscribers_gained": _integer(_value(row, "subscribers")),
        "unique_viewers": _integer(_value(row, "unique_viewers")),
        "new_viewers": _integer(_value(row, "new_viewers")),
        "returning_viewers": _integer(_value(row, "returning_viewers")),
    }
    if metrics["average_percentage_viewed"] is None:
        duration = metrics["duration_sec"]
        average = metrics["average_view_duration_sec"]
        if duration and average is not None:
            metrics["average_percentage_viewed"] = min(1.0, average / duration)
    core = (
        "impressions",
        "impressions_ctr",
        "views",
        "watch_time_hours",
        "average_view_duration_sec",
    )
    missing = tuple(name for name in core if metrics[name] is None)
    retention = {
        key.removeprefix("retention ").replace(" ", "_"): value
        for key, raw in row.items()
        if key.startswith("retention ") and (value := _percent(raw)) is not None
    }
    traffic = {
        key.removeprefix("traffic source ").replace(" ", "_"): value
        for key, raw in row.items()
        if key.startswith("traffic source ") and (value := _percent(raw)) is not None
    }
    return VideoPerformanceSnapshot(
        snapshot_id=snapshot_id,
        channel_id=channel.channel_id,
        video_id=video_id,
        title=title,
        published_at=_value(row, "published_at"),
        captured_at=captured_at,
        observation_window=(
            observation_window or _value(row, "observation_window") or "unknown"
        ).strip(),
        retention_checkpoints=retention,
        traffic_sources=traffic,
        source_artifact_path=source_path,
        completeness="complete" if not missing else "partial",
        missing_metrics=missing,
        metadata={"source_row": row_number, "source_sha256": digest},
        **metrics,
    )


def write_performance_snapshot(channel: ChannelRef, snapshot: VideoPerformanceSnapshot) -> Path:
    directory = channel.analytics_snapshots_dir / _slug(snapshot.video_id)
    path = directory / f"{snapshot.snapshot_id}.json"
    payload = json.loads(json.dumps(asdict(snapshot), ensure_ascii=False))
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8-sig"))
        if existing != payload:
            raise YouTubeCsvImportError(f"Immutable snapshot collision at {path}.")
        return path
    _write_json_atomic(path, payload)
    return path


def _value(row: dict[str, str], name: str) -> str:
    return next((row[alias] for alias in ALIASES[name] if row.get(alias)), "")


def _row_has_video(row: dict[str, str]) -> bool:
    return bool(_value(row, "video_id") or _value(row, "title"))


def _normalize_header(value: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value.casefold()).split())


def _number(value: str) -> float | None:
    text = value.strip().replace(",", "")
    if not text or text in {"-", "--"}:
        return None
    try:
        return float(text.rstrip("%"))
    except ValueError as exc:
        raise YouTubeCsvImportError(f"Invalid numeric value {value!r}.") from exc


def _integer(value: str) -> int | None:
    number = _number(value)
    return int(round(number)) if number is not None else None


def _percent(value: str) -> float | None:
    number = _number(value)
    if number is None:
        return None
    return max(0.0, min(1.0, number / 100.0))


def _duration(value: str) -> float | None:
    text = value.strip()
    if not text or text in {"-", "--"}:
        return None
    if ":" not in text:
        return _number(text)
    try:
        parts = [float(item) for item in text.split(":")]
    except ValueError as exc:
        raise YouTubeCsvImportError(f"Invalid duration {value!r}.") from exc
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    raise YouTubeCsvImportError(f"Invalid duration {value!r}.")


def _timestamp(value: str | None) -> str:
    if value is None:
        return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise YouTubeCsvImportError("captured_at must be an ISO 8601 timestamp.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", value.strip()).strip("-._").lower()


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temporary.replace(path)
