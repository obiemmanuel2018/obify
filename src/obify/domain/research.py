from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


ClaimStatus = Literal["verified", "uncertain", "unsupported"]
ResearchRequirementStatus = Literal[
    "supported",
    "conflicting",
    "unresolved",
    "not_applicable",
]
ResearchRequirementType = Literal[
    "factual",
    "evidence_directive",
    "conditional_evidence",
]
ResearchContractStatus = Literal["ready", "needs_resolution"]


@dataclass(frozen=True)
class ResearchSource:
    """One source used to ground a factual video."""

    source_id: str
    title: str
    url: str | None = None
    publisher: str | None = None
    published_at: str | None = None
    source_type: str | None = None
    notes: str | None = None


@dataclass(frozen=True)
class ResearchClaim:
    """A claim with support status and source references."""

    claim_id: str
    text: str
    status: ClaimStatus = "verified"
    source_ids: tuple[str, ...] = ()
    notes: str | None = None


@dataclass(frozen=True)
class ResearchDossier:
    """Evidence package used before source-grounded script development."""

    topic: str
    summary: str | None = None
    sources: tuple[ResearchSource, ...] = ()
    claims: tuple[ResearchClaim, ...] = ()
    timeline: tuple[dict[str, Any], ...] = ()
    quotes: tuple[dict[str, Any], ...] = ()
    uncertainties: tuple[str, ...] = ()
    visual_opportunities: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ResearchRequirementResolution:
    """Resolution of one creator-selected evidence requirement."""

    requirement_id: str
    requirement: str
    status: ResearchRequirementStatus
    claim_ids: tuple[str, ...] = ()
    source_ids: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    match_method: str = "semantic"
    requirement_type: ResearchRequirementType = "factual"


@dataclass(frozen=True)
class SelectedOpportunityResearchContract:
    """Auditable reconciliation between a selected preview and episode research."""

    opportunity_id: str
    preview_id: str
    evidence_map_id: str
    requirements: tuple[ResearchRequirementResolution, ...]
    status: ResearchContractStatus
    schema_version: int = 2
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ResearchEvidencePacket:
    """Compact role-specific view of a ResearchDossier for agent handoff."""

    role: str
    topic: str
    status: str
    summary: str | None = None
    claims: tuple[dict[str, Any], ...] = ()
    sources: tuple[dict[str, Any], ...] = ()
    uncertainties: tuple[str, ...] = ()
    timeline: tuple[dict[str, Any], ...] = ()
    quotes: tuple[dict[str, Any], ...] = ()
    visual_opportunities: tuple[str, ...] = ()
    instructions: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
