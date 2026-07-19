from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from obify.domain.market_catalog import MarketEvidenceCatalog, MarketScanManifest
from obify.domain.market_intelligence import (
    PublicChannelRecord,
    PublicEvidenceLifecycle,
    PublicVideoRecord,
)
from obify.intelligence.shared.io_safety import IntelligenceResourceLimitError, read_bounded_text
from obify.storage import ChannelRef


class MarketStoreError(ValueError):
    """Raised when the expiring public-market cache is malformed or unsafe."""


MAX_MARKET_CATALOG_BYTES = 100_000_000


@dataclass(frozen=True)
class MarketStorePaths:
    root: Path
    current: Path
    scans: Path
    expiry_index: Path

    def scan_dir(self, scan_id: str) -> Path:
        if not scan_id.startswith("market-scan-") or not scan_id.replace("-", "").isalnum():
            raise MarketStoreError(f"Unsafe market scan ID: {scan_id!r}")
        return self.scans / scan_id


def market_store_paths(channel: ChannelRef) -> MarketStorePaths:
    root = channel.root / "cache" / "intelligence" / "public-youtube"
    return MarketStorePaths(
        root=root,
        current=root / "current.json",
        scans=root / "scans",
        expiry_index=root / "expiry-index.json",
    )


def load_market_catalog(
    channel: ChannelRef,
    scan_id: str | None = None,
) -> MarketEvidenceCatalog | None:
    paths = market_store_paths(channel)
    path = paths.scan_dir(scan_id) / "catalog.json" if scan_id else paths.current
    if not path.exists():
        return None
    try:
        payload = json.loads(read_bounded_text(path, max_bytes=MAX_MARKET_CATALOG_BYTES))
    except (IntelligenceResourceLimitError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise MarketStoreError(f"Could not read market catalog {path}: {exc}") from exc
    catalog = _catalog_from_mapping(payload, path=path)
    if catalog.channel_id != channel.channel_id:
        raise MarketStoreError(f"Market catalog channel mismatch in {path}.")
    return catalog


def load_fresh_market_catalog(
    channel: ChannelRef,
    *,
    profile_source_sha256: str,
    as_of: str,
) -> MarketEvidenceCatalog | None:
    catalog = load_market_catalog(channel)
    if catalog is None:
        return None
    if catalog.profile_source_sha256 != profile_source_sha256:
        return None
    if _timestamp(catalog.expires_at) <= _timestamp(as_of):
        return None
    return catalog


def write_market_scan(
    channel: ChannelRef,
    *,
    manifest: MarketScanManifest,
    catalog: MarketEvidenceCatalog,
    raw_artifacts: dict[str, dict[str, Any]],
) -> tuple[Path, Path]:
    paths = market_store_paths(channel)
    scan_dir = paths.scan_dir(manifest.scan_id)
    scan_dir.mkdir(parents=True, exist_ok=True)
    for relative_name, payload in sorted(raw_artifacts.items()):
        target = _safe_artifact_path(scan_dir, relative_name)
        _write_json_atomic(target, payload)
    manifest_path = scan_dir / "manifest.json"
    catalog_path = scan_dir / "catalog.json"
    _write_json_atomic(manifest_path, asdict(manifest))
    _write_json_atomic(catalog_path, asdict(catalog))
    _write_json_atomic(paths.current, asdict(catalog))
    _write_json_atomic(
        paths.expiry_index,
        {
            "schema_version": 1,
            "current_scan_id": catalog.scan_id,
            "generated_at": catalog.generated_at,
            "expires_at": catalog.expires_at,
            "delete_by": catalog.expires_at,
            "catalog_path": catalog.catalog_path,
            "manifest_path": catalog.manifest_path,
        },
    )
    return manifest_path, catalog_path


def _catalog_from_mapping(value: Any, *, path: Path) -> MarketEvidenceCatalog:
    if not isinstance(value, dict):
        raise MarketStoreError(f"{path} must contain a JSON object.")
    try:
        videos = tuple(_video_from_mapping(item) for item in value.get("videos", ()))
        channels = tuple(_channel_from_mapping(item) for item in value.get("channels", ()))
        query_video_ids = _id_mapping(value.get("query_video_ids"))
        tracked_video_ids = _id_mapping(value.get("tracked_channel_video_ids"))
        return MarketEvidenceCatalog(
            scan_id=str(value["scan_id"]),
            channel_id=str(value["channel_id"]),
            profile_source_sha256=str(value["profile_source_sha256"]),
            analysis_mode=str(value["analysis_mode"]),
            generated_at=str(value["generated_at"]),
            expires_at=str(value["expires_at"]),
            manifest_path=str(value["manifest_path"]),
            catalog_path=str(value["catalog_path"]),
            videos=videos,
            channels=channels,
            query_video_ids=query_video_ids,
            tracked_channel_video_ids=tracked_video_ids,
            own_channel_id=_optional_string(value.get("own_channel_id")),
            attribution=str(value.get("attribution") or "YouTube Data API"),
            contains_derived_market_metrics=bool(
                value.get("contains_derived_market_metrics", False)
            ),
            youtube_derived_metrics_approval_id=_optional_string(
                value.get("youtube_derived_metrics_approval_id")
            ),
            youtube_api_project_id=_optional_string(value.get("youtube_api_project_id")),
            youtube_policy_version=_optional_string(value.get("youtube_policy_version")),
            approved_metric_families=_string_tuple(value.get("approved_metric_families")),
            schema_version=int(value.get("schema_version", 1)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise MarketStoreError(f"Malformed market catalog {path}: {exc}") from exc


def _video_from_mapping(value: Any) -> PublicVideoRecord:
    if not isinstance(value, dict):
        raise MarketStoreError("Market catalog video records must be objects.")
    return PublicVideoRecord(
        record_id=str(value["record_id"]),
        video_id=str(value["video_id"]),
        channel_id=str(value["channel_id"]),
        title=str(value["title"]),
        description=str(value.get("description") or ""),
        published_at=str(value["published_at"]),
        duration=_optional_string(value.get("duration")),
        category_id=_optional_string(value.get("category_id")),
        statistics=_statistics(value.get("statistics")),
        source_url=str(value["source_url"]),
        lifecycle=_lifecycle(value.get("lifecycle")),
        provenance_class=str(value.get("provenance_class") or "fact"),
        live_broadcast_content=_optional_string(value.get("live_broadcast_content")),
        has_live_streaming_details=bool(value.get("has_live_streaming_details", False)),
    )


def _channel_from_mapping(value: Any) -> PublicChannelRecord:
    if not isinstance(value, dict):
        raise MarketStoreError("Market catalog channel records must be objects.")
    return PublicChannelRecord(
        record_id=str(value["record_id"]),
        channel_id=str(value["channel_id"]),
        title=str(value["title"]),
        description=str(value.get("description") or ""),
        published_at=_optional_string(value.get("published_at")),
        country=_optional_string(value.get("country")),
        statistics=_statistics(value.get("statistics")),
        source_url=str(value["source_url"]),
        lifecycle=_lifecycle(value.get("lifecycle")),
        provenance_class=str(value.get("provenance_class") or "fact"),
    )


def _lifecycle(value: Any) -> PublicEvidenceLifecycle:
    if not isinstance(value, dict):
        raise MarketStoreError("Public record lifecycle must be an object.")
    return PublicEvidenceLifecycle(
        retrieved_at=str(value["retrieved_at"]),
        refresh_by=str(value["refresh_by"]),
        delete_by=str(value["delete_by"]),
    )


def _statistics(value: Any) -> dict[str, int | None]:
    if not isinstance(value, dict):
        return {}
    result: dict[str, int | None] = {}
    for key, item in value.items():
        if item is None:
            result[str(key)] = None
        elif isinstance(item, int) and not isinstance(item, bool):
            result[str(key)] = item
    return result


def _id_mapping(value: Any) -> dict[str, tuple[str, ...]]:
    if not isinstance(value, dict):
        return {}
    return {
        str(key): tuple(str(item) for item in items if isinstance(item, str))
        for key, items in value.items()
        if isinstance(items, list)
    }


def _safe_artifact_path(scan_dir: Path, relative_name: str) -> Path:
    relative = Path(relative_name)
    if relative.is_absolute():
        raise MarketStoreError("Raw artifact paths must be relative.")
    root = scan_dir.resolve()
    target = (scan_dir / relative).resolve()
    try:
        target.relative_to(root)
    except ValueError as exc:
        raise MarketStoreError("Raw artifact path escaped the market scan directory.") from exc
    return target


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _timestamp(value: str) -> datetime:
    candidate = value.strip().replace("Z", "+00:00")
    parsed = datetime.fromisoformat(candidate)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _optional_string(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _string_tuple(value: Any) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(str(item) for item in value if isinstance(item, str))
