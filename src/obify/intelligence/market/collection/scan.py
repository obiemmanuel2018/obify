from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from obify.domain.market_catalog import MarketEvidenceCatalog, MarketScanManifest
from obify.domain.market_intelligence import PublicChannelRecord, PublicVideoRecord
from obify.intelligence.market.collection.normalization import (
    MarketNormalizationError,
    evidence_lifecycle,
    next_page_token,
    normalize_public_channel,
    normalize_public_video,
    playlist_video_ids,
    response_items,
    search_video_ids,
    uploads_playlist_id,
)
from obify.intelligence.market.collection.query_plan import MarketResearchPlan
from obify.intelligence.market.collection.store import (
    MarketStoreError,
    load_fresh_market_catalog,
    market_store_paths,
    write_market_scan,
)
from obify.intelligence.youtube.public.api import PublicYouTubeApiError, PublicYouTubeDataApi
from obify.storage import ChannelRef


class MarketScanError(RuntimeError):
    """Raised when a public market scan cannot satisfy its local contract."""


class MarketScanQuotaExceeded(MarketScanError):
    """Raised before a request would exceed its configured local limit."""


@dataclass(frozen=True)
class MarketScanOptions:
    captured_at: str = ""
    record_ttl_days: int = 30
    max_results_per_page: int = 25
    max_pages_per_query: int = 1
    search_request_limit: int = 100
    data_request_limit: int = 1_000
    refresh: bool = False
    query_progress: Callable[[int, int], None] | None = None
    enrichment_progress: Callable[[str, int], None] | None = None


@dataclass(frozen=True)
class MarketScanQuota:
    search_requests: int
    search_request_limit: int
    data_requests: int
    data_request_limit: int


@dataclass(frozen=True)
class MarketScanResult:
    catalog: MarketEvidenceCatalog
    manifest: MarketScanManifest | None
    quota: MarketScanQuota
    reused: bool
    manifest_path: Path
    catalog_path: Path


class _QuotaLedger:
    def __init__(self, *, search_limit: int, data_limit: int) -> None:
        self.search_limit = search_limit
        self.data_limit = data_limit
        self.search_requests = 0
        self.data_requests = 0

    def reserve_search(self) -> None:
        if self.search_requests + 1 > self.search_limit:
            raise MarketScanQuotaExceeded(
                f"Public YouTube search request limit exceeded ({self.search_limit})."
            )
        self.search_requests += 1

    def reserve_data(self) -> None:
        if self.data_requests + 1 > self.data_limit:
            raise MarketScanQuotaExceeded(
                f"Public YouTube data request limit exceeded ({self.data_limit})."
            )
        self.data_requests += 1

    def snapshot(self) -> MarketScanQuota:
        return MarketScanQuota(
            search_requests=self.search_requests,
            search_request_limit=self.search_limit,
            data_requests=self.data_requests,
            data_request_limit=self.data_limit,
        )


def scan_public_youtube_market(
    channel: ChannelRef,
    *,
    plan: MarketResearchPlan,
    tracked_channel_ids: tuple[str, ...],
    own_channel_id: str | None = None,
    api: PublicYouTubeDataApi,
    options: MarketScanOptions | None = None,
) -> MarketScanResult:
    """Collect exact public API records into an expiring, score-free catalog."""

    options = options or MarketScanOptions()
    _validate_options(options)
    captured = _timestamp(options.captured_at)
    captured_at = _iso_timestamp(captured)
    paths = market_store_paths(channel)
    if not options.refresh:
        existing = load_fresh_market_catalog(
            channel,
            profile_source_sha256=plan.profile_source_sha256,
            as_of=captured_at,
        )
        if (
            existing is not None
            and existing.analysis_mode == plan.analysis_mode
            and existing.youtube_derived_metrics_approval_id
            == plan.youtube_derived_metrics_approval_id
            and existing.youtube_api_project_id == plan.youtube_api_project_id
            and existing.youtube_policy_version == plan.youtube_policy_version
            and existing.approved_metric_families == plan.approved_metric_families
        ):
            return MarketScanResult(
                catalog=existing,
                manifest=None,
                quota=MarketScanQuota(
                    0, options.search_request_limit, 0, options.data_request_limit
                ),
                reused=True,
                manifest_path=channel.root / existing.manifest_path,
                catalog_path=channel.root / existing.catalog_path,
            )

    scan_id = _scan_id(plan, captured_at)
    scan_dir = paths.scan_dir(scan_id)
    lifecycle = evidence_lifecycle(
        retrieved_at=captured_at,
        ttl_days=options.record_ttl_days,
    )
    ledger = _QuotaLedger(
        search_limit=options.search_request_limit,
        data_limit=options.data_request_limit,
    )
    warnings = list(plan.warnings)
    partial = False
    raw: dict[str, dict[str, Any]] = {}
    query_matches: dict[str, tuple[str, ...]] = {}
    collected_video_ids: list[str] = []

    if any(query.content_format == "shorts" for query in plan.queries):
        warnings.append(
            "The search API short-duration filter is a candidate set, not proof of Shorts publication."
        )
    for query_number, query in enumerate(plan.queries, start=1):
        if options.query_progress is not None:
            options.query_progress(query_number, len(plan.queries))
        matches: list[str] = []
        page_token: str | None = None
        for page_number in range(1, options.max_pages_per_query + 1):
            try:
                ledger.reserve_search()
                payload = api.search_videos(
                    query.text,
                    published_after=_published_after(captured, query.horizon_days),
                    max_results=options.max_results_per_page,
                    page_token=page_token,
                    region_code=query.region,
                    relevance_language=query.language,
                    content_format=query.content_format,
                )
            except (MarketScanQuotaExceeded, PublicYouTubeApiError) as exc:
                warnings.append(f"{query.query_id} page {page_number}: {exc}")
                partial = True
                break
            raw_name = f"search-pages/{query.query_id}-{page_number:03d}.json"
            raw[raw_name] = payload
            _extend_unique(matches, search_video_ids(payload))
            page_token = next_page_token(payload)
            if page_token is None:
                break
        query_matches[query.query_id] = tuple(matches)
        _extend_unique(collected_video_ids, matches)

    collection_channel_ids = tuple(
        dict.fromkeys(
            (
                *tracked_channel_ids,
                *((own_channel_id,) if own_channel_id is not None else ()),
            )
        )
    )
    tracked_matches: dict[str, tuple[str, ...]] = {}
    channel_items: list[dict[str, Any]] = []
    tracked_payloads = _collect_channel_payloads(
        api,
        collection_channel_ids,
        ledger=ledger,
        raw=raw,
        prefix="tracked",
        warnings=warnings,
    )
    if len(tracked_payloads) < _expected_chunks(collection_channel_ids):
        partial = True
    for payload in tracked_payloads:
        channel_items.extend(response_items(payload))
    for item in channel_items:
        channel_id = str(item.get("id") or "").strip()
        if not channel_id or channel_id not in collection_channel_ids:
            continue
        playlist_id = uploads_playlist_id(item)
        if playlist_id is None:
            warnings.append(f"Tracked channel {channel_id} has no accessible uploads playlist.")
            partial = True
            tracked_matches[channel_id] = ()
            continue
        uploads, upload_partial = _collect_playlist_uploads(
            api,
            channel_id=channel_id,
            playlist_id=playlist_id,
            ledger=ledger,
            raw=raw,
            options=options,
            warnings=warnings,
        )
        partial = partial or upload_partial
        tracked_matches[channel_id] = uploads
        _extend_unique(collected_video_ids, uploads)
    for channel_id in collection_channel_ids:
        tracked_matches.setdefault(channel_id, ())

    if collected_video_ids and options.enrichment_progress is not None:
        options.enrichment_progress("videos", len(collected_video_ids))
    video_payloads = _collect_video_payloads(
        api,
        tuple(collected_video_ids),
        ledger=ledger,
        raw=raw,
        warnings=warnings,
    )
    if len(video_payloads) < _expected_chunks(tuple(collected_video_ids)):
        partial = True
    video_items = [item for payload in video_payloads for item in response_items(payload)]
    videos, normalization_warnings = _normalize_videos(video_items, lifecycle=lifecycle)
    if normalization_warnings:
        warnings.extend(normalization_warnings)
        partial = True

    available_video_ids = {record.video_id for record in videos}
    unavailable_count = len(set(collected_video_ids) - available_video_ids)
    if unavailable_count:
        warnings.append(
            f"{unavailable_count} discovered video(s) were unavailable during enrichment."
        )
        partial = True
    query_matches = {
        key: tuple(video_id for video_id in values if video_id in available_video_ids)
        for key, values in query_matches.items()
    }
    tracked_matches = {
        key: tuple(video_id for video_id in values if video_id in available_video_ids)
        for key, values in tracked_matches.items()
    }

    known_channel_ids = {
        str(item.get("id") or "").strip() for item in channel_items if item.get("id")
    }
    required_channel_ids = tuple(
        dict.fromkeys((*collection_channel_ids, *(record.channel_id for record in videos)))
    )
    missing_channel_ids = tuple(
        channel_id for channel_id in required_channel_ids if channel_id not in known_channel_ids
    )
    if missing_channel_ids and options.enrichment_progress is not None:
        options.enrichment_progress("channels", len(missing_channel_ids))
    additional_channel_payloads = _collect_channel_payloads(
        api,
        missing_channel_ids,
        ledger=ledger,
        raw=raw,
        prefix="enriched",
        warnings=warnings,
    )
    if len(additional_channel_payloads) < _expected_chunks(missing_channel_ids):
        partial = True
    for payload in additional_channel_payloads:
        channel_items.extend(response_items(payload))
    channels, normalization_warnings = _normalize_channels(channel_items, lifecycle=lifecycle)
    if normalization_warnings:
        warnings.extend(normalization_warnings)
        partial = True

    relative_scan_dir = channel.relative_path(scan_dir)
    manifest_relative = f"{relative_scan_dir}/manifest.json"
    catalog_relative = f"{relative_scan_dir}/catalog.json"
    raw_paths = tuple(f"{relative_scan_dir}/{name}" for name in sorted(raw))
    catalog = MarketEvidenceCatalog(
        scan_id=scan_id,
        channel_id=channel.channel_id,
        profile_source_sha256=plan.profile_source_sha256,
        analysis_mode=plan.analysis_mode,
        generated_at=captured_at,
        expires_at=lifecycle.delete_by,
        manifest_path=manifest_relative,
        catalog_path=catalog_relative,
        videos=videos,
        channels=channels,
        query_video_ids=query_matches,
        tracked_channel_video_ids=tracked_matches,
        own_channel_id=own_channel_id,
        youtube_derived_metrics_approval_id=plan.youtube_derived_metrics_approval_id,
        youtube_api_project_id=plan.youtube_api_project_id,
        youtube_policy_version=plan.youtube_policy_version,
        approved_metric_families=plan.approved_metric_families,
    )
    completed_at = _iso_timestamp(datetime.now(timezone.utc))
    quota = ledger.snapshot()
    manifest = MarketScanManifest(
        scan_id=scan_id,
        channel_id=channel.channel_id,
        profile_source_sha256=plan.profile_source_sha256,
        analysis_mode=plan.analysis_mode,
        started_at=captured_at,
        completed_at=completed_at,
        expires_at=lifecycle.delete_by,
        query_ids=tuple(query.query_id for query in plan.queries),
        search_requests=quota.search_requests,
        data_requests=quota.data_requests,
        pages_fetched=sum(
            1
            for name in raw
            if name.startswith("search-pages/") or name.startswith("playlist-items/")
        ),
        video_count=len(videos),
        channel_count=len(channels),
        partial=partial,
        warnings=tuple(dict.fromkeys(warnings)),
        raw_artifact_paths=raw_paths,
        catalog_path=catalog_relative,
        youtube_derived_metrics_approval_id=plan.youtube_derived_metrics_approval_id,
        youtube_api_project_id=plan.youtube_api_project_id,
        youtube_policy_version=plan.youtube_policy_version,
        approved_metric_families=plan.approved_metric_families,
        own_channel_id=own_channel_id,
    )
    try:
        manifest_path, catalog_path = write_market_scan(
            channel,
            manifest=manifest,
            catalog=catalog,
            raw_artifacts=raw,
        )
    except (MarketStoreError, OSError, UnicodeError) as exc:
        raise MarketScanError(f"Could not persist public market scan: {exc}") from exc
    return MarketScanResult(
        catalog=catalog,
        manifest=manifest,
        quota=quota,
        reused=False,
        manifest_path=manifest_path,
        catalog_path=catalog_path,
    )


def _collect_channel_payloads(
    api: PublicYouTubeDataApi,
    channel_ids: tuple[str, ...],
    *,
    ledger: _QuotaLedger,
    raw: dict[str, dict[str, Any]],
    prefix: str,
    warnings: list[str],
) -> list[dict[str, Any]]:
    payloads: list[dict[str, Any]] = []
    for index, chunk in enumerate(_chunks(channel_ids, 50), start=1):
        try:
            ledger.reserve_data()
            payload = api.list_channels(chunk)
        except (MarketScanQuotaExceeded, PublicYouTubeApiError) as exc:
            warnings.append(f"channels.list {prefix} chunk {index}: {exc}")
            continue
        raw[f"channels/{prefix}-{index:03d}.json"] = payload
        payloads.append(payload)
    return payloads


def _collect_playlist_uploads(
    api: PublicYouTubeDataApi,
    *,
    channel_id: str,
    playlist_id: str,
    ledger: _QuotaLedger,
    raw: dict[str, dict[str, Any]],
    options: MarketScanOptions,
    warnings: list[str],
) -> tuple[tuple[str, ...], bool]:
    result: list[str] = []
    page_token: str | None = None
    partial = False
    channel_key = hashlib.sha256(channel_id.encode("utf-8")).hexdigest()[:16]
    for page_number in range(1, options.max_pages_per_query + 1):
        try:
            ledger.reserve_data()
            payload = api.list_playlist_items(
                playlist_id,
                max_results=options.max_results_per_page,
                page_token=page_token,
            )
        except (MarketScanQuotaExceeded, PublicYouTubeApiError) as exc:
            warnings.append(f"uploads {channel_id} page {page_number}: {exc}")
            partial = True
            break
        raw[f"playlist-items/{channel_key}-{page_number:03d}.json"] = payload
        _extend_unique(result, playlist_video_ids(payload))
        page_token = next_page_token(payload)
        if page_token is None:
            break
    return tuple(result), partial


def _collect_video_payloads(
    api: PublicYouTubeDataApi,
    video_ids: tuple[str, ...],
    *,
    ledger: _QuotaLedger,
    raw: dict[str, dict[str, Any]],
    warnings: list[str],
) -> list[dict[str, Any]]:
    payloads: list[dict[str, Any]] = []
    for index, chunk in enumerate(_chunks(video_ids, 50), start=1):
        try:
            ledger.reserve_data()
            payload = api.list_videos(chunk)
        except (MarketScanQuotaExceeded, PublicYouTubeApiError) as exc:
            warnings.append(f"videos.list chunk {index}: {exc}")
            continue
        raw[f"videos/chunk-{index:03d}.json"] = payload
        payloads.append(payload)
    return payloads


def _normalize_videos(
    items: Iterable[dict[str, Any]],
    *,
    lifecycle,
) -> tuple[tuple[PublicVideoRecord, ...], tuple[str, ...]]:
    records: dict[str, PublicVideoRecord] = {}
    warnings: list[str] = []
    for index, item in enumerate(items):
        try:
            record = normalize_public_video(item, lifecycle=lifecycle)
        except MarketNormalizationError as exc:
            warnings.append(f"video item {index}: {exc}")
            continue
        records[record.video_id] = record
    return tuple(records.values()), tuple(warnings)


def _normalize_channels(
    items: Iterable[dict[str, Any]],
    *,
    lifecycle,
) -> tuple[tuple[PublicChannelRecord, ...], tuple[str, ...]]:
    records: dict[str, PublicChannelRecord] = {}
    warnings: list[str] = []
    for index, item in enumerate(items):
        try:
            record = normalize_public_channel(item, lifecycle=lifecycle)
        except MarketNormalizationError as exc:
            warnings.append(f"channel item {index}: {exc}")
            continue
        records[record.channel_id] = record
    return tuple(records.values()), tuple(warnings)


def _scan_id(plan: MarketResearchPlan, captured_at: str) -> str:
    material = "|".join(
        (
            plan.channel_id,
            plan.profile_source_sha256,
            captured_at,
            plan.youtube_derived_metrics_approval_id or "catalog",
            plan.youtube_api_project_id or "no-api-project",
            plan.youtube_policy_version or "no-policy-version",
            *plan.approved_metric_families,
            *(query.query_id for query in plan.queries),
        )
    )
    return "market-scan-" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


def _published_after(captured: datetime, horizon_days: int) -> str:
    return _iso_timestamp(captured - timedelta(days=horizon_days))


def _timestamp(value: str) -> datetime:
    if not value.strip():
        return datetime.now(timezone.utc)
    candidate = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise MarketScanError("captured_at must be an ISO 8601 timestamp.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso_timestamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _chunks(values: tuple[str, ...], size: int) -> tuple[tuple[str, ...], ...]:
    return tuple(values[index : index + size] for index in range(0, len(values), size))


def _expected_chunks(values: tuple[str, ...]) -> int:
    return len(_chunks(values, 50))


def _extend_unique(target: list[str], values: Iterable[str]) -> None:
    known = set(target)
    for value in values:
        if value not in known:
            known.add(value)
            target.append(value)


def _validate_options(options: MarketScanOptions) -> None:
    if not 1 <= options.record_ttl_days <= 30:
        raise MarketScanError("record_ttl_days must be between 1 and 30.")
    if not 1 <= options.max_results_per_page <= 50:
        raise MarketScanError("max_results_per_page must be between 1 and 50.")
    if not 1 <= options.max_pages_per_query <= 10:
        raise MarketScanError("max_pages_per_query must be between 1 and 10.")
    if options.search_request_limit < 1 or options.data_request_limit < 1:
        raise MarketScanError("request limits must be positive.")
