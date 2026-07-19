from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


NicheDiscoveryStatus = Literal[
    "draft",
    "recommended",
    "manual_review",
    "insufficient_evidence",
]


@dataclass(frozen=True)
class NicheDiscoveryBrief:
    """Creator constraints for a pre-channel niche discovery run."""

    interest: str
    audience: str
    language: str = "en"
    regions: tuple[str, ...] = ()
    formats: tuple[str, ...] = ("long_form",)
    horizon_days: int = 180
    constraints: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.interest.strip():
            raise ValueError("niche discovery interest cannot be empty")
        if not self.audience.strip():
            raise ValueError("niche discovery audience cannot be empty")
        if not self.language.strip():
            raise ValueError("niche discovery language cannot be empty")
        if not 7 <= self.horizon_days <= 730:
            raise ValueError("niche discovery horizon_days must be between 7 and 730")


@dataclass(frozen=True)
class NicheAngle:
    """One source-linkable channel angle proposed for creator review."""

    angle_id: str
    name: str
    niche: str
    target_audience: str
    channel_promise: str
    differentiation: str
    seed_queries: tuple[str, ...]
    content_pillars: tuple[str, ...]
    first_video_ideas: tuple[str, ...]
    suggested_channel_names: tuple[str, ...]
    production_format: str
    production_fit: str
    risks: tuple[str, ...] = ()
    evidence_record_ids: tuple[str, ...] = ()
    evidence_summary: str = ""
    unknowns: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.angle_id.strip():
            raise ValueError("niche angle_id cannot be empty")
        for label, value in (
            ("name", self.name),
            ("niche", self.niche),
            ("target_audience", self.target_audience),
            ("channel_promise", self.channel_promise),
            ("differentiation", self.differentiation),
            ("production_format", self.production_format),
            ("production_fit", self.production_fit),
        ):
            if not value.strip():
                raise ValueError(f"niche angle {label} cannot be empty")
        if not 1 <= len(self.seed_queries) <= 3:
            raise ValueError("niche angles require between one and three seed queries")
        if not 3 <= len(self.content_pillars) <= 6:
            raise ValueError("niche angles require between three and six content pillars")
        if not 5 <= len(self.first_video_ideas) <= 12:
            raise ValueError("niche angles require between five and twelve first video ideas")
        if not 1 <= len(self.suggested_channel_names) <= 5:
            raise ValueError("niche angles require between one and five channel names")


@dataclass(frozen=True)
class NicheDiscoveryReport:
    """Explainable pre-channel recommendation with explicit creator control."""

    run_id: str
    status: NicheDiscoveryStatus
    brief: NicheDiscoveryBrief
    angles: tuple[NicheAngle, ...]
    generated_at: str
    expires_at: str | None
    analysis_mode: str
    recommendation_basis: str
    recommended_angle_id: str | None = None
    alternative_angle_ids: tuple[str, ...] = ()
    rationale: str = ""
    unknowns: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()
    scan_id: str | None = None
    catalog_path: str | None = None
    agent_trace: dict[str, Any] = field(default_factory=dict)
    creator_selection_required: bool = True
    schema_version: int = 1

    def __post_init__(self) -> None:
        ids = tuple(angle.angle_id for angle in self.angles)
        if len(ids) != len(set(ids)):
            raise ValueError("niche discovery angle IDs must be unique")
        if self.status == "recommended":
            if self.recommended_angle_id not in ids:
                raise ValueError("recommended niche reports require a known recommended angle")
            if len(self.alternative_angle_ids) < 2:
                raise ValueError("recommended niche reports require at least two alternatives")
        elif self.recommended_angle_id is not None:
            raise ValueError(f"{self.status} niche reports cannot declare a winner")
        if any(value not in ids for value in self.alternative_angle_ids):
            raise ValueError("niche report alternatives must reference known angles")
        if not self.creator_selection_required:
            raise ValueError("niche discovery must require explicit creator selection")

    def angle(self, angle_id: str) -> NicheAngle | None:
        return next((angle for angle in self.angles if angle.angle_id == angle_id), None)
