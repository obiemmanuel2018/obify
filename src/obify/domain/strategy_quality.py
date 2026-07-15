from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


StrategyEvidenceClass = Literal[
    "fact",
    "inference",
    "creative_judgment",
    "missing_evidence",
]
StrategyQualityDimension = Literal[
    "evidence_coverage",
    "freshness",
    "confidence",
    "duplication",
    "contradiction",
    "overfitting",
]
StrategyQualitySeverity = Literal["info", "warning"]
StrategyFreshness = Literal["current", "stale", "expired", "unknown", "invalid"]


@dataclass(frozen=True)
class StrategyQualityFinding:
    """One deterministic, advisory strategy-quality observation."""

    code: str
    dimension: StrategyQualityDimension
    severity: StrategyQualitySeverity
    message: str
    recommendation: str = ""
    subject_id: str = ""
    source_path: str = ""
    evidence_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class StrategyProvenanceEntry:
    """Human-readable classification and source trace for one strategy claim."""

    path: str
    classification: StrategyEvidenceClass
    summary: str
    source_path: str = ""
    source_sha256: str = ""
    evidence_ids: tuple[str, ...] = ()
    confidence: float | None = None
    freshness: StrategyFreshness = "unknown"
    observed_at: str | None = None


@dataclass(frozen=True)
class StrategyQualityReport:
    """Explainable quality review for channel memory and one optional episode."""

    channel_id: str
    status: Literal["ready", "advisory"]
    checks: dict[StrategyQualityDimension, bool]
    findings: tuple[StrategyQualityFinding, ...] = ()
    provenance: tuple[StrategyProvenanceEntry, ...] = ()
    opportunity_id: str | None = None
    memory_version: str = ""
    evaluated_at: str = ""
    metadata: dict[str, object] = field(default_factory=dict)
