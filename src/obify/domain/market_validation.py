from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


ReplayMatchStatus = Literal["matched", "mismatched"]
StabilityStatus = Literal["stable", "advisory", "unstable"]
PilotVerdict = Literal["above_baseline", "inconclusive", "below_baseline"]
CalibrationStatus = Literal["insufficient_evidence", "advisory", "calibrated"]


@dataclass(frozen=True)
class MarketReplayCandidate:
    opportunity_id: str
    bundle_id: str
    rank: int
    eligibility: str
    overall_score: float
    confidence: float
    component_scores: dict[str, float] = field(default_factory=dict)
    penalties: dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.rank < 1:
            raise ValueError("replay candidate rank must be positive")
        if not 0.0 <= self.overall_score <= 1.0:
            raise ValueError("replay candidate score must be between 0 and 1")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("replay candidate confidence must be between 0 and 1")


@dataclass(frozen=True)
class MarketDecisionReplayFixture:
    replay_id: str
    channel_id: str
    decision_id: str
    decision_status: str
    winner_bundle_id: str | None
    evidence_map_id: str
    scan_id: str
    signal_set_id: str
    source_memory_version: str
    decision_analysis_version: str
    evidence_analysis_version: str
    signal_analysis_version: str
    weight_profile_id: str
    decision_weights: dict[str, float]
    minimum_confidence: float
    minimum_recommendation_margin: float
    candidates: tuple[MarketReplayCandidate, ...]
    source_record_ids: tuple[str, ...]
    formula_versions: tuple[str, ...]
    decision_sha256: str
    evidence_sha256: str
    signal_sha256: str
    captured_at: str
    expires_at: str
    delete_by: str
    replay_match_status: ReplayMatchStatus = "matched"
    warnings: tuple[str, ...] = ()
    schema_version: int = 1

    def __post_init__(self) -> None:
        if not self.replay_id.startswith("market-replay-"):
            raise ValueError("market replay IDs must start with market-replay-")
        if len({item.opportunity_id for item in self.candidates}) != len(self.candidates):
            raise ValueError("market replay candidates must be unique")
        if not 0.0 <= self.minimum_confidence <= 1.0:
            raise ValueError("market replay confidence threshold must be between 0 and 1")
        if not 0.0 <= self.minimum_recommendation_margin <= 1.0:
            raise ValueError("market replay margin threshold must be between 0 and 1")
        for digest in (self.decision_sha256, self.evidence_sha256, self.signal_sha256):
            if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest):
                raise ValueError("market replay hashes must be lowercase SHA256 values")


@dataclass(frozen=True)
class MarketStabilityScenario:
    scenario_id: str
    changed_weight: str
    weight_multiplier: float
    leader_bundle_id: str | None
    decision_status: str
    candidate_order: tuple[str, ...]
    top_three_bundle_ids: tuple[str, ...]
    maximum_rank_shift: int


@dataclass(frozen=True)
class MarketStabilityReport:
    report_id: str
    channel_id: str
    decision_id: str
    weight_profile_id: str
    perturbation_fraction: float
    status: StabilityStatus
    leader_retention_rate: float
    decision_status_retention_rate: float
    mean_top_three_overlap: float
    maximum_rank_shift: int
    scenarios: tuple[MarketStabilityScenario, ...]
    generated_at: str
    analysis_version: str
    warnings: tuple[str, ...] = ()
    changes_decision_weights: bool = False
    schema_version: int = 1

    def __post_init__(self) -> None:
        for value in (
            self.perturbation_fraction,
            self.leader_retention_rate,
            self.decision_status_retention_rate,
            self.mean_top_three_overlap,
        ):
            if not 0.0 <= value <= 1.0:
                raise ValueError("market stability rates must be between 0 and 1")
        if self.changes_decision_weights:
            raise ValueError("market stability evaluation cannot change decision weights")


@dataclass(frozen=True)
class MarketPilotOutcome:
    outcome_id: str
    channel_id: str
    decision_id: str
    opportunity_id: str
    bundle_id: str
    video_id: str
    snapshot_id: str
    observation_window: str
    primary_metric: str
    observed_value: float
    baseline_value: float
    baseline_sample_size: int
    baseline_video_ids: tuple[str, ...]
    relative_delta: float
    verdict: PilotVerdict
    confidence_at_decision: float
    rank_at_decision: int
    was_engine_winner: bool
    decision_analysis_version: str
    weight_profile_id: str
    recorded_at: str
    selection_was_explicit: bool = True
    schema_version: int = 1

    def __post_init__(self) -> None:
        if not self.outcome_id.startswith("market-outcome-"):
            raise ValueError("market outcome IDs must start with market-outcome-")
        if self.baseline_sample_size < 1:
            raise ValueError("market outcomes require a comparable baseline")
        if not 0.0 <= self.confidence_at_decision <= 1.0:
            raise ValueError("outcome confidence must be between 0 and 1")
        if not self.selection_was_explicit:
            raise ValueError("market pilot outcomes require explicit creator selection")


@dataclass(frozen=True)
class MarketCalibrationBand:
    band_id: str
    lower_bound: float
    upper_bound: float
    sample_size: int
    mean_confidence: float | None
    empirical_success_rate: float | None


@dataclass(frozen=True)
class MarketCalibrationVersion:
    decision_analysis_version: str
    weight_profile_id: str
    sample_size: int
    channel_count: int
    empirical_success_rate: float | None
    brier_score: float | None


@dataclass(frozen=True)
class MarketCalibrationReport:
    report_id: str
    status: CalibrationStatus
    generated_at: str
    total_outcomes: int
    resolved_outcomes: int
    channel_count: int
    minimum_resolved_outcomes: int
    minimum_channel_count: int
    bands: tuple[MarketCalibrationBand, ...]
    versions: tuple[MarketCalibrationVersion, ...]
    brier_score: float | None
    recommended_action: str
    warnings: tuple[str, ...]
    changes_decision_weights: bool = False
    analysis_version: str = "market-calibration-v1"
    schema_version: int = 1

    def __post_init__(self) -> None:
        if self.total_outcomes < self.resolved_outcomes or self.resolved_outcomes < 0:
            raise ValueError("market calibration outcome counts are invalid")
        if self.changes_decision_weights:
            raise ValueError("market calibration reports cannot change decision weights")


@dataclass(frozen=True)
class MarketValidationReport:
    report_id: str
    channel_id: str
    replay: MarketDecisionReplayFixture
    stability: MarketStabilityReport
    calibration: MarketCalibrationReport
    generated_at: str
    production_triggered: bool = False
    publishing_triggered: bool = False
    schema_version: int = 1

    def __post_init__(self) -> None:
        if self.production_triggered or self.publishing_triggered:
            raise ValueError("market validation cannot trigger production or publishing")
