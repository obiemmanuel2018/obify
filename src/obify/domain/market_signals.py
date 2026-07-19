from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal


MarketMetricFamily = Literal[
    "market_interest",
    "breakout",
    "persistence",
    "saturation",
    "whitespace",
    "evidence_confidence",
]
MarketSignalStatus = Literal["available", "insufficient_evidence"]


@dataclass(frozen=True)
class MarketSignal:
    """One explicitly approved Obify-derived diagnostic for a topic cluster."""

    signal_id: str
    cluster_id: str
    metric_family: MarketMetricFamily
    status: MarketSignalStatus
    value: float | None
    unit: Literal["index_0_1"]
    interpretation: str
    formula_id: str
    formula_version: str
    source_record_ids: tuple[str, ...]
    counter_evidence_record_ids: tuple[str, ...]
    inputs: dict[str, Any]
    warnings: tuple[str, ...]
    generated_at: str
    expires_at: str
    delete_by: str
    youtube_derived_metrics_approval_id: str
    youtube_api_project_id: str
    youtube_policy_version: str
    provenance_class: Literal["inference"] = "inference"
    disclosure: str = "Obify-derived metric; not a YouTube metric."

    def __post_init__(self) -> None:
        if not self.source_record_ids:
            raise ValueError("market signals require source record IDs")
        if self.status == "available":
            if self.value is None or not 0.0 <= self.value <= 1.0:
                raise ValueError("available market signals require a value between 0 and 1")
        elif self.value is not None:
            raise ValueError("insufficient-evidence market signals cannot contain a value")
        if not self.youtube_derived_metrics_approval_id:
            raise ValueError("market signals require a derived-metrics approval ID")
        if not self.youtube_api_project_id:
            raise ValueError("market signals require a YouTube API project ID")
        if _timestamp(self.generated_at) > _timestamp(self.expires_at) or _timestamp(
            self.expires_at
        ) > _timestamp(self.delete_by):
            raise ValueError(
                "market signal lifecycle must satisfy generated_at <= expires_at <= delete_by"
            )


@dataclass(frozen=True)
class MarketSignalSet:
    """Approved diagnostics over one fresh evidence map, never an opportunity ranking."""

    signal_set_id: str
    channel_id: str
    scan_id: str
    evidence_map_id: str
    metric_families: tuple[MarketMetricFamily, ...]
    signals: tuple[MarketSignal, ...]
    generated_at: str
    expires_at: str
    delete_by: str
    analysis_version: str
    youtube_derived_metrics_approval_id: str
    youtube_api_project_id: str
    youtube_policy_version: str
    warnings: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
    contains_derived_market_metrics: bool = True
    recommendation_ready: bool = False
    creator_selection_required: bool = True
    schema_version: int = 1

    def __post_init__(self) -> None:
        if not self.contains_derived_market_metrics:
            raise ValueError("market signal sets must declare derived metrics")
        if self.recommendation_ready:
            raise ValueError("Phase 24 signal sets cannot declare recommendation readiness")
        if not self.creator_selection_required:
            raise ValueError("market signal sets must preserve creator control")
        if len(set(self.metric_families)) != len(self.metric_families):
            raise ValueError("market signal sets cannot repeat metric families")
        if _timestamp(self.generated_at) > _timestamp(self.expires_at) or _timestamp(
            self.expires_at
        ) > _timestamp(self.delete_by):
            raise ValueError(
                "market signal-set lifecycle must satisfy generated_at <= expires_at <= delete_by"
            )
        signal_ids = tuple(signal.signal_id for signal in self.signals)
        if len(set(signal_ids)) != len(signal_ids):
            raise ValueError("market signal sets cannot repeat signal IDs")
        coordinates = tuple((signal.cluster_id, signal.metric_family) for signal in self.signals)
        if len(set(coordinates)) != len(coordinates):
            raise ValueError("market signal sets cannot repeat cluster metric families")
        for signal in self.signals:
            if signal.metric_family not in self.metric_families:
                raise ValueError("market signal uses an undeclared metric family")
            if (
                signal.youtube_derived_metrics_approval_id
                != self.youtube_derived_metrics_approval_id
                or signal.youtube_api_project_id != self.youtube_api_project_id
                or signal.youtube_policy_version != self.youtube_policy_version
            ):
                raise ValueError("market signal approval provenance does not match its set")


def _timestamp(value: str) -> datetime:
    candidate = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise ValueError("market signal timestamps must use ISO 8601") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)
