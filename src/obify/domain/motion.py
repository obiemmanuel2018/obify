from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


MotionProviderKind = Literal["fal", "depthflow", "ffmpeg"]
MotionStatus = Literal["planned", "ready", "rendered", "failed", "skipped"]
MotionTreatment = Literal["still", "depthflow"]
MotionIntensity = Literal["micro", "subtle", "expressive"]
MotionDirection = Literal["centered", "left", "right", "up", "down"]


@dataclass(frozen=True)
class MotionDecision:
    """Auditable per-clip choice to preserve a still or create bounded local motion."""

    clip_id: str
    treatment: MotionTreatment
    reason: str
    preset: str | None = None
    intensity: MotionIntensity | None = None
    direction: MotionDirection | None = None
    risk_flags: tuple[str, ...] = ()
    confidence: float = 0.0
    source: str = "deterministic"


@dataclass(frozen=True)
class MotionSegment:
    """One provider-rendered portion of a motion clip."""

    segment_id: str
    clip_id: str
    provider: MotionProviderKind
    output_path: str
    start_sec: float
    duration_sec: float
    status: MotionStatus = "planned"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MotionClip:
    """Motion-ready video clip derived from an image or pass-through video asset."""

    clip_id: str
    source_asset_id: str
    provider: MotionProviderKind
    output_path: str
    start_sec: float
    end_sec: float
    duration_sec: float
    motion_intent: str
    status: MotionStatus = "planned"
    segments: tuple[MotionSegment, ...] = ()
    params: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MotionProviderRequest:
    """Provider-facing request created from a motion clip plan."""

    request_id: str
    clip_id: str
    provider: MotionProviderKind
    source_path: str
    output_path: str
    duration_sec: float
    params: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MotionProviderResult:
    """Provider execution result for one request."""

    request_id: str
    clip_id: str
    provider: MotionProviderKind
    output_path: str
    status: MotionStatus
    duration_sec: float | None = None
    report_path: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MotionQualityReport:
    """Quality status for rendered motion clips."""

    status: Literal["passed", "failed", "skipped"] = "skipped"
    checked_clip_ids: tuple[str, ...] = ()
    failed_clip_ids: tuple[str, ...] = ()
    findings: tuple[dict[str, Any], ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MotionPlan:
    """Provider-agnostic motion plan for all visual clips in an episode."""

    provider: MotionProviderKind
    decisions: tuple[MotionDecision, ...] = ()
    clips: tuple[MotionClip, ...] = ()
    requests: tuple[MotionProviderRequest, ...] = ()
    results: tuple[MotionProviderResult, ...] = ()
    quality: MotionQualityReport | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
