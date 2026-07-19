from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal


MarketReferenceRole = Literal["support", "counter_evidence"]


@dataclass(frozen=True)
class MarketReferenceLead:
    """Public-market reference supplied as a research lead, never a script fact."""

    record_id: str
    source_url: str
    evidence_role: MarketReferenceRole
    content_format: str
    title_fingerprint: str

    def __post_init__(self) -> None:
        if not self.record_id or not self.source_url:
            raise ValueError("market reference leads require record IDs and source URLs")
        if len(self.title_fingerprint) != 64:
            raise ValueError("market reference title fingerprints must be SHA-256 values")


@dataclass(frozen=True)
class MarketCreativeStrategy:
    """Shared evidence, differentiation, and no-copying contract for production."""

    strategy_id: str
    market_decision_id: str
    evidence_bundle_id: str
    opportunity_id: str
    cluster_id: str
    references: tuple[MarketReferenceLead, ...]
    market_facts: tuple[str, ...]
    market_inferences: tuple[str, ...]
    counter_evidence: tuple[str, ...]
    differentiation_requirements: tuple[str, ...]
    research_requirements: tuple[str, ...]
    script_requirements: tuple[str, ...]
    retention_requirements: tuple[str, ...]
    visual_requirements: tuple[str, ...]
    packaging_requirements: tuple[str, ...]
    no_copying_rules: tuple[str, ...]
    review_checks: tuple[str, ...]
    generated_at: str
    expires_at: str
    analysis_version: str
    youtube_derived_metrics_approval_id: str
    creator_selection_required: bool = True
    provenance_class: Literal["creative_judgment"] = "creative_judgment"
    schema_version: int = 1

    def __post_init__(self) -> None:
        if not self.creator_selection_required:
            raise ValueError("market creative strategy requires explicit creator selection")
        if _timestamp(self.generated_at) > _timestamp(self.expires_at):
            raise ValueError("market creative strategy cannot expire before generation")
        if not self.references:
            raise ValueError("market creative strategy requires source-linked research leads")
        record_ids = tuple(item.record_id for item in self.references)
        if len(set(record_ids)) != len(record_ids):
            raise ValueError("market creative strategy cannot repeat reference records")
        required_sections = (
            self.differentiation_requirements,
            self.research_requirements,
            self.script_requirements,
            self.retention_requirements,
            self.visual_requirements,
            self.packaging_requirements,
            self.no_copying_rules,
            self.review_checks,
        )
        if any(not section for section in required_sections):
            raise ValueError("market creative strategy sections cannot be empty")


def _timestamp(value: str) -> datetime:
    candidate = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise ValueError("market creative timestamps must use ISO 8601") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)
