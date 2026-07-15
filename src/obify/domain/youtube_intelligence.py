from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from obify.domain.channel_memory import MemoryItemStatus


StrategyLessonCategory = Literal["topic", "packaging", "retention", "audience", "format", "cadence"]


@dataclass(frozen=True)
class EvidenceRecord:
    evidence_id: str
    source_type: str
    channel_id: str
    video_id: str = ""
    observation_window: str = "unknown"
    captured_at: str = ""
    observation: str = ""
    raw_artifact_path: str = ""
    freshness: str = "current"
    reliability: str = "reported"
    privacy: str = "aggregate"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class VideoPerformanceSnapshot:
    snapshot_id: str
    channel_id: str
    video_id: str
    title: str = ""
    published_at: str = ""
    captured_at: str = ""
    observation_window: str = "unknown"
    duration_sec: float | None = None
    impressions: int | None = None
    impressions_ctr: float | None = None
    views: int | None = None
    watch_time_hours: float | None = None
    average_view_duration_sec: float | None = None
    average_percentage_viewed: float | None = None
    subscribers_gained: int | None = None
    unique_viewers: int | None = None
    new_viewers: int | None = None
    returning_viewers: int | None = None
    retention_checkpoints: dict[str, float] = field(default_factory=dict)
    traffic_sources: dict[str, float] = field(default_factory=dict)
    source_type: str = "youtube_studio_csv"
    source_artifact_path: str = ""
    completeness: str = "partial"
    missing_metrics: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PerformanceBaseline:
    observation_window: str
    sample_size: int
    metrics: dict[str, float] = field(default_factory=dict)
    video_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class StrategyLesson:
    lesson_id: str
    category: StrategyLessonCategory
    statement: str
    recommended_action: str = ""
    evidence_ids: tuple[str, ...] = ()
    confidence: float = 0.0
    sample_size: int = 1
    applies_to: tuple[str, ...] = ()
    created_at: str = ""
    reviewed_at: str = ""
    expires_at: str = ""
    status: MemoryItemStatus = "candidate"
    superseded_by: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class EpisodePostmortem:
    postmortem_id: str
    channel_id: str
    episode_id: str
    video_id: str
    snapshot_id: str
    created_at: str
    observation_window: str
    baseline: PerformanceBaseline | None = None
    comparisons: dict[str, float | None] = field(default_factory=dict)
    strengths: tuple[str, ...] = ()
    cautions: tuple[str, ...] = ()
    candidate_lessons: tuple[StrategyLesson, ...] = ()
    strategy_opportunity_id: str = ""
    viewer_promise: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
