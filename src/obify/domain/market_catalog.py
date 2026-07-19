from __future__ import annotations

from dataclasses import dataclass

from obify.domain.market_intelligence import PublicChannelRecord, PublicVideoRecord


@dataclass(frozen=True)
class MarketScanManifest:
    """Reproducible account of one public YouTube collection run."""

    scan_id: str
    channel_id: str
    profile_source_sha256: str
    analysis_mode: str
    started_at: str
    completed_at: str
    expires_at: str
    query_ids: tuple[str, ...]
    search_requests: int
    data_requests: int
    pages_fetched: int
    video_count: int
    channel_count: int
    partial: bool
    warnings: tuple[str, ...]
    raw_artifact_paths: tuple[str, ...]
    catalog_path: str
    youtube_derived_metrics_approval_id: str | None = None
    youtube_api_project_id: str | None = None
    youtube_policy_version: str | None = None
    approved_metric_families: tuple[str, ...] = ()
    own_channel_id: str | None = None
    schema_version: int = 1


@dataclass(frozen=True)
class MarketEvidenceCatalog:
    """Fresh exact API records and source mappings with no derived market score."""

    scan_id: str
    channel_id: str
    profile_source_sha256: str
    analysis_mode: str
    generated_at: str
    expires_at: str
    manifest_path: str
    catalog_path: str
    videos: tuple[PublicVideoRecord, ...]
    channels: tuple[PublicChannelRecord, ...]
    query_video_ids: dict[str, tuple[str, ...]]
    tracked_channel_video_ids: dict[str, tuple[str, ...]]
    attribution: str = "YouTube Data API"
    contains_derived_market_metrics: bool = False
    youtube_derived_metrics_approval_id: str | None = None
    youtube_api_project_id: str | None = None
    youtube_policy_version: str | None = None
    approved_metric_families: tuple[str, ...] = ()
    own_channel_id: str | None = None
    schema_version: int = 1

    def __post_init__(self) -> None:
        if self.contains_derived_market_metrics:
            raise ValueError("market evidence catalogs cannot contain derived market metrics")
