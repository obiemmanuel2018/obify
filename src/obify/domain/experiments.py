from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from obify.domain.youtube_intelligence import StrategyLessonCategory


ExperimentStatus = Literal["planned", "running", "concluded", "cancelled"]
ExperimentDirection = Literal["increase", "decrease"]
ExperimentVerdict = Literal["supported", "contradicted", "inconclusive"]
LearningEventType = Literal["created", "strengthened", "weakened", "contradicted", "expired"]
VariantKind = Literal["title", "thumbnail", "hook", "format"]


@dataclass(frozen=True)
class CreativeVariant:
    variant_id: str
    kind: VariantKind
    value: str
    deployed: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ExperimentOutcome:
    snapshot_id: str
    observation_window: str
    primary_metric: str
    observed_value: float
    baseline_value: float
    baseline_sample_size: int
    baseline_video_ids: tuple[str, ...] = ()
    relative_delta: float = 0.0
    expected_effect: float = 0.0
    verdict: ExperimentVerdict = "inconclusive"
    evidence_confidence: float = 0.0
    evaluated_at: str = ""


@dataclass(frozen=True)
class CreativeExperiment:
    experiment_id: str
    channel_id: str
    hypothesis: str
    category: StrategyLessonCategory
    primary_metric: str
    video_id: str
    pattern_key: str
    expected_direction: ExperimentDirection = "increase"
    variants: tuple[CreativeVariant, ...] = ()
    linked_lesson_id: str = ""
    created_at: str = ""
    concluded_at: str = ""
    status: ExperimentStatus = "planned"
    outcome: ExperimentOutcome | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ExperimentCollection:
    channel_id: str
    experiments: tuple[CreativeExperiment, ...] = ()
    schema_version: int = 1
    document_version: int = 1


@dataclass(frozen=True)
class LearningEvent:
    event_id: str
    lesson_id: str
    event_type: LearningEventType
    previous_confidence: float
    new_confidence: float
    previous_sample_size: int
    new_sample_size: int
    evidence_ids: tuple[str, ...]
    reason: str
    evaluated_at: str
    experiment_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class LearningPattern:
    pattern_key: str
    category: StrategyLessonCategory
    hypothesis: str
    experiment_ids: tuple[str, ...]
    video_ids: tuple[str, ...]
    supported_count: int
    contradicted_count: int
    inconclusive_count: int
    confidence: float
    state: str
    recommended_next_action: str


@dataclass(frozen=True)
class LearningReport:
    channel_id: str
    generated_at: str
    patterns: tuple[LearningPattern, ...] = ()
    events: tuple[LearningEvent, ...] = ()
    updated_lesson_ids: tuple[str, ...] = ()
