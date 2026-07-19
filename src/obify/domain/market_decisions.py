from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from obify.domain.market_intelligence import (
    OpportunityEvidenceBundle,
    VideoOpportunityDecision,
)


CandidateEligibility = Literal["eligible", "manual_review", "rejected"]


@dataclass(frozen=True)
class OpportunityCandidateAssessment:
    """Explainable channel-relative assessment for one market opportunity."""

    opportunity_id: str
    bundle_id: str
    rank: int
    eligibility: CandidateEligibility
    component_scores: dict[str, float]
    penalties: dict[str, float]
    overall_score: float
    confidence: float
    reasons: tuple[str, ...]
    unknowns: tuple[str, ...]
    source_signal_ids: tuple[str, ...]
    source_performance_snapshot_ids: tuple[str, ...]
    duplicate_of: str | None = None
    closest_episode_similarity: float | None = None

    def __post_init__(self) -> None:
        if self.rank < 1:
            raise ValueError("opportunity assessment rank must be positive")
        for field_name, value in (
            ("overall_score", self.overall_score),
            ("confidence", self.confidence),
        ):
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{field_name} must be between 0 and 1")


@dataclass(frozen=True)
class MarketOpportunityDecisionArtifact:
    """Durable Phase 25 decision with bundles and ranking explanations."""

    decision: VideoOpportunityDecision
    bundles: tuple[OpportunityEvidenceBundle, ...]
    assessments: tuple[OpportunityCandidateAssessment, ...]
    evidence_map_id: str
    signal_set_id: str
    source_memory_version: str
    generated_at: str
    expires_at: str
    delete_by: str
    analysis_version: str
    youtube_derived_metrics_approval_id: str
    metadata: dict[str, Any] = field(default_factory=dict)
    creator_selection_required: bool = True
    schema_version: int = 1

    def __post_init__(self) -> None:
        if not self.creator_selection_required:
            raise ValueError("market opportunity decisions require creator selection")
        if self.decision.generated_at != self.generated_at:
            raise ValueError("decision and artifact generated_at values must match")
        if self.decision.expires_at != self.expires_at:
            raise ValueError("decision and artifact expires_at values must match")
        if _timestamp(self.generated_at) > _timestamp(self.expires_at) or _timestamp(
            self.expires_at
        ) > _timestamp(self.delete_by):
            raise ValueError("market decision lifecycle must satisfy generated_at <= expires_at <= delete_by")
        bundle_ids = tuple(bundle.bundle_id for bundle in self.bundles)
        if len(set(bundle_ids)) != len(bundle_ids):
            raise ValueError("market opportunity decisions cannot repeat bundle IDs")
        assessment_ids = tuple(item.opportunity_id for item in self.assessments)
        if len(set(assessment_ids)) != len(assessment_ids):
            raise ValueError("market opportunity decisions cannot repeat opportunities")
        if {item.bundle_id for item in self.assessments} - set(bundle_ids):
            raise ValueError("opportunity assessments must reference stored bundles")


def _timestamp(value: str) -> datetime:
    candidate = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise ValueError("market decision timestamps must use ISO 8601") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)
