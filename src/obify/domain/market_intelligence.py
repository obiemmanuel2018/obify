from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


MarketAnalysisMode = Literal["catalog", "approved_analytics"]
DecisionStatus = Literal["recommended", "manual_review", "insufficient_evidence"]
ProvenanceClass = Literal["fact", "inference", "creative_judgment"]


@dataclass(frozen=True)
class MarketProfile:
    """Channel-scoped definition of the public market Obify should inspect."""

    channel_id: str
    niche: str
    audience: str
    language: str = "en"
    regions: tuple[str, ...] = ()
    formats: tuple[str, ...] = ("long_form",)
    horizon_days: int = 90
    seed_topics: tuple[str, ...] = ()
    seed_queries: tuple[str, ...] = ()
    exclusions: tuple[str, ...] = ()
    own_channel_id: str | None = None
    tracked_channel_ids: tuple[str, ...] = ()
    objectives: tuple[str, ...] = ()
    max_queries: int = 20
    schema_version: int = 1
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MarketQuery:
    """One deterministic public-market search request planned by Obify."""

    query_id: str
    text: str
    intent: str
    rationale: str
    language: str
    region: str | None
    content_format: str
    horizon_days: int


@dataclass(frozen=True)
class PublicEvidenceLifecycle:
    """Refresh and deletion boundaries attached to every public API record."""

    retrieved_at: str
    refresh_by: str
    delete_by: str


@dataclass(frozen=True)
class PublicVideoRecord:
    """Exact public video fields plus provenance; no custom score belongs here."""

    record_id: str
    video_id: str
    channel_id: str
    title: str
    description: str
    published_at: str
    duration: str | None
    category_id: str | None
    statistics: dict[str, int | None]
    source_url: str
    lifecycle: PublicEvidenceLifecycle
    provenance_class: ProvenanceClass = "fact"
    live_broadcast_content: str | None = None
    has_live_streaming_details: bool = False


@dataclass(frozen=True)
class PublicChannelRecord:
    """Exact public channel fields plus freshness and deletion metadata."""

    record_id: str
    channel_id: str
    title: str
    description: str
    published_at: str | None
    country: str | None
    statistics: dict[str, int | None]
    source_url: str
    lifecycle: PublicEvidenceLifecycle
    provenance_class: ProvenanceClass = "fact"


@dataclass(frozen=True)
class DerivedMetricsApproval:
    """Auditable operator record permitting explicitly approved market analysis."""

    approval_id: str
    api_project_id: str
    approved_use_case: str
    effective_date: str
    policy_version: str
    source_reference: str
    approved_metric_families: tuple[str, ...]
    statistical_retention_days: int
    metadata_refresh_days: int
    status: Literal["active", "suspended", "revoked"] = "active"
    schema_version: int = 1


@dataclass(frozen=True)
class MarketAnalysisAccess:
    """Resolved fail-closed analysis mode for one invocation."""

    mode: MarketAnalysisMode
    reason: str
    approval: DerivedMetricsApproval | None = None


@dataclass(frozen=True)
class OpportunityEvidenceBundle:
    """Facts and judgments supporting one future opportunity decision."""

    bundle_id: str
    opportunity_id: str
    source_record_ids: tuple[str, ...]
    facts: tuple[str, ...]
    inferences: tuple[str, ...]
    creative_judgments: tuple[str, ...]
    counter_evidence: tuple[str, ...]
    generated_at: str
    expires_at: str
    analysis_version: str
    youtube_derived_metrics_approval_id: str | None = None


@dataclass(frozen=True)
class VideoOpportunityDecision:
    """Explainable answer to what the channel should consider creating next."""

    decision_id: str
    channel_id: str
    status: DecisionStatus
    winner_bundle_id: str | None
    alternative_bundle_ids: tuple[str, ...]
    rationale: str
    confidence: float | None
    unknowns: tuple[str, ...]
    generated_at: str
    expires_at: str
    analysis_version: str
    creator_selection_required: bool = True

    def __post_init__(self) -> None:
        if self.status == "recommended":
            if not self.winner_bundle_id:
                raise ValueError("recommended decisions require a winner_bundle_id")
            if len(self.alternative_bundle_ids) < 2:
                raise ValueError("recommended decisions require at least two alternatives")
        elif self.winner_bundle_id is not None:
            raise ValueError(f"{self.status} decisions cannot declare a winner")
        if self.confidence is not None and not 0.0 <= self.confidence <= 1.0:
            raise ValueError("decision confidence must be between 0 and 1")
        if not self.creator_selection_required:
            raise ValueError("opportunity decisions must require explicit creator selection")
