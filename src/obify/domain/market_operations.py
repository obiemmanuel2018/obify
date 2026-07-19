from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


WatchKind = Literal["topic", "query", "channel"]
AlertSeverity = Literal["info", "warning", "error"]
RefreshJobStatus = Literal["disabled", "not_due", "ready", "blocked"]


@dataclass(frozen=True)
class MarketWatchEntry:
    entry_id: str
    kind: WatchKind
    value: str
    enabled: bool = True

    def __post_init__(self) -> None:
        if not self.entry_id.startswith("market-watch-"):
            raise ValueError("market watch IDs must start with market-watch-")
        if not self.value.strip():
            raise ValueError("market watch entries require a value")


@dataclass(frozen=True)
class MarketOperationsPolicy:
    channel_id: str
    scheduling_enabled: bool = False
    refresh_interval_hours: int = 168
    daily_search_request_budget: int = 100
    daily_data_request_budget: int = 1_000
    automatic_expiry_cleanup_enabled: bool = False
    watchlist: tuple[MarketWatchEntry, ...] = ()
    document_version: int = 1
    schema_version: int = 1
    production_triggered: bool = False
    publishing_triggered: bool = False

    def __post_init__(self) -> None:
        if self.refresh_interval_hours < 1:
            raise ValueError("market refresh interval must be positive")
        if self.daily_search_request_budget < 1 or self.daily_data_request_budget < 1:
            raise ValueError("market operations budgets must be positive")
        if len({item.entry_id for item in self.watchlist}) != len(self.watchlist):
            raise ValueError("market watch entries must have unique IDs")
        if self.document_version < 1:
            raise ValueError("market operations document_version must be positive")
        if self.production_triggered or self.publishing_triggered:
            raise ValueError("market operations policy cannot trigger production or publishing")


@dataclass(frozen=True)
class MarketOperationsAlert:
    code: str
    severity: AlertSeverity
    message: str
    remediation: str


@dataclass(frozen=True)
class MarketQuotaUsage:
    utc_date: str
    search_requests: int
    search_request_budget: int
    data_requests: int
    data_request_budget: int

    @property
    def within_budget(self) -> bool:
        return (
            self.search_requests <= self.search_request_budget
            and self.data_requests <= self.data_request_budget
        )


@dataclass(frozen=True)
class MarketRefreshJob:
    job_id: str
    channel_id: str
    status: RefreshJobStatus
    reason: str
    due_at: str | None
    evaluated_at: str
    estimated_search_requests: int
    estimated_data_requests: int
    remaining_search_budget: int
    remaining_data_budget: int
    scheduling_enabled: bool
    scan_only: bool = True
    production_triggered: bool = False
    publishing_triggered: bool = False

    def __post_init__(self) -> None:
        if not self.job_id.startswith("market-refresh-job-"):
            raise ValueError("market refresh job IDs must start with market-refresh-job-")
        if not self.scan_only or self.production_triggered or self.publishing_triggered:
            raise ValueError("market refresh jobs may only run public evidence collection")


@dataclass(frozen=True)
class MarketCleanupAction:
    action: Literal["delete_file", "delete_directory"]
    relative_path: str
    reason: str
    delete_by: str
    applied: bool = False


@dataclass(frozen=True)
class MarketCleanupReport:
    cleanup_id: str
    channel_id: str
    evaluated_at: str
    dry_run: bool
    actions: tuple[MarketCleanupAction, ...]
    deleted_files: int
    deleted_directories: int
    warnings: tuple[str, ...] = ()
    production_triggered: bool = False
    publishing_triggered: bool = False

    def __post_init__(self) -> None:
        if self.production_triggered or self.publishing_triggered:
            raise ValueError("market cleanup cannot trigger production or publishing")


@dataclass(frozen=True)
class MarketOperationsStatus:
    status_id: str
    channel_id: str
    evaluated_at: str
    policy_present: bool
    scheduling_enabled: bool
    automatic_expiry_cleanup_enabled: bool
    current_scan_id: str | None
    current_catalog_generated_at: str | None
    current_catalog_expires_at: str | None
    refresh_due: bool
    approval_mode: str
    approval_id: str | None
    approval_status: str | None
    policy_version: str | None
    quota: MarketQuotaUsage
    alerts: tuple[MarketOperationsAlert, ...]
    refresh_job: MarketRefreshJob
    watchlist_count: int
    enabled_watchlist_count: int
    production_triggered: bool = False
    publishing_triggered: bool = False

    def __post_init__(self) -> None:
        if self.production_triggered or self.publishing_triggered:
            raise ValueError("market operations status cannot trigger production or publishing")


@dataclass(frozen=True)
class MarketOperationsEvent:
    event_id: str
    channel_id: str
    action: str
    mode: str
    occurred_at: str
    outcome: str
    artifact_ids: tuple[str, ...] = ()
    production_triggered: bool = False
    publishing_triggered: bool = False

    def __post_init__(self) -> None:
        if not self.event_id.startswith("market-ops-event-"):
            raise ValueError("market operations event IDs must start with market-ops-event-")
        if self.production_triggered or self.publishing_triggered:
            raise ValueError("market operations events cannot trigger production or publishing")
