from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


TopicOpportunityStatus = Literal[
    "candidate",
    "shortlisted",
    "selected",
    "produced",
    "rejected",
]


@dataclass(frozen=True)
class ChannelStrategy:
    """Stable, channel-scoped creative direction."""

    schema_version: int = 1
    channel_id: str | None = None
    channel_promise: str = ""
    target_audience: str = ""
    content_pillars: tuple[str, ...] = ()
    exclusions: tuple[str, ...] = ()
    preferred_formats: tuple[str, ...] = ()
    duration_bands_sec: tuple[tuple[int, int], ...] = ()
    voice_principles: tuple[str, ...] = ()
    evidence_principles: tuple[str, ...] = ()
    visual_principles: tuple[str, ...] = ()
    packaging_principles: tuple[str, ...] = ()
    retention_principles: tuple[str, ...] = ()
    goals: tuple[str, ...] = ()
    priorities: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TopicOpportunity:
    """One human-authored or generated candidate for a future video."""

    opportunity_id: str
    topic: str
    angle: str = ""
    audience_question: str = ""
    target_viewer: str = ""
    viewer_tension: str = ""
    viewer_promise: str = ""
    click_trigger: str = ""
    payoff: str = ""
    title_directions: tuple[str, ...] = ()
    thumbnail_concept: str = ""
    title_thumbnail_relationship: str = ""
    opening_contract: str = ""
    retention_spine: tuple[str, ...] = ()
    must_cover_evidence: tuple[str, ...] = ()
    visual_proof_opportunities: tuple[str, ...] = ()
    risks: tuple[str, ...] = ()
    constraints: tuple[str, ...] = ()
    applicable_lessons: tuple[str, ...] = ()
    evidence_ids: tuple[str, ...] = ()
    scores: dict[str, float] = field(default_factory=dict)
    overall_score: float | None = None
    rationale: str = ""
    confidence: float | None = None
    status: TopicOpportunityStatus = "candidate"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class EpisodeStrategyBrief:
    """Compact channel-strategy handoff for one production run."""

    opportunity_id: str
    topic: str
    angle: str = ""
    reason_to_make: str = ""
    target_viewer: str = ""
    viewer_tension: str = ""
    viewer_promise: str = ""
    click_trigger: str = ""
    payoff: str = ""
    title_directions: tuple[str, ...] = ()
    thumbnail_concept: str = ""
    title_thumbnail_relationship: str = ""
    opening_contract: str = ""
    retention_spine: tuple[str, ...] = ()
    must_cover_evidence: tuple[str, ...] = ()
    visual_proof_opportunities: tuple[str, ...] = ()
    risks: tuple[str, ...] = ()
    constraints: tuple[str, ...] = ()
    applicable_lessons: tuple[str, ...] = ()
    strategy_version: int = 1
    evidence_ids: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class StrategyProvenance:
    """Traceable source details for loaded channel memory."""

    source_path: str
    source_sha256: str
    schema_version: int
    document_version: int = 1
    channel_id: str | None = None
    source_type: str = "channel_strategy_yaml"
    item_count: int | None = None
