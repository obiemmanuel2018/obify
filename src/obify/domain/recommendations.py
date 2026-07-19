from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from obify.domain.channel_strategy import TopicOpportunity


@dataclass(frozen=True)
class OpportunityScorecard:
    """Explainable deterministic score for one next-video candidate."""

    component_scores: dict[str, float] = field(default_factory=dict)
    weights: dict[str, float] = field(default_factory=dict)
    unknown_factors: tuple[str, ...] = ()
    base_score: float = 0.0
    penalties: dict[str, float] = field(default_factory=dict)
    overall_score: float = 0.0
    confidence: float = 0.0
    duplicate_of: str | None = None
    duplicate_similarity: float | None = None
    closest_reference_id: str | None = None
    closest_reference_source: str | None = None
    closest_reference_similarity: float | None = None
    coverage_classification: str | None = None
    coverage_reference_id: str | None = None
    coverage_overlap: float | None = None
    coverage_differentiation_terms: tuple[str, ...] = ()
    rationale: str = ""


@dataclass(frozen=True)
class NextVideoQueue:
    """Versioned, explicitly selected queue of ranked video opportunities."""

    channel_id: str
    opportunities: tuple[TopicOpportunity, ...] = ()
    schema_version: int = 1
    document_version: int = 1
    selected_opportunity_id: str | None = None
    source_memory_version: str = ""
    generated_at: str = ""
    weights: dict[str, float] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
