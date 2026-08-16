from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


SequenceType = Literal[
    "continuous_action",
    "same_moment",
    "location_continuity",
    "editorial_progression",
    "montage",
    "independent",
]
SequenceExecutionStrategy = Literal["still_chain", "video_chain", "independent"]
SequenceQualityStatus = Literal["ready", "degraded", "disabled"]
SequenceAnchorKind = Literal[
    "character",
    "look",
    "condition",
    "prop",
    "environment",
    "lighting",
    "geography",
    "vehicle",
]


@dataclass(frozen=True)
class ContinuityStateSnapshot:
    """Observable world state at one boundary of a sequential shot."""

    characters: dict[str, str] = field(default_factory=dict)
    wardrobe: dict[str, str] = field(default_factory=dict)
    physical_condition: dict[str, str] = field(default_factory=dict)
    props: dict[str, str] = field(default_factory=dict)
    environment: dict[str, str] = field(default_factory=dict)
    lighting: str | None = None
    geography: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SequenceAnchor:
    """One invariant subject or world feature shared by linked shots."""

    anchor_id: str
    kind: SequenceAnchorKind
    description: str
    invariants: tuple[str, ...] = ()
    reference_images: tuple[str, ...] = ()


@dataclass(frozen=True)
class SequenceShot:
    """A shot and its boundary-compatible action/state contract."""

    clip_id: str
    request_id: str
    order: int
    predecessor_clip_id: str | None = None
    predecessor_request_id: str | None = None
    action_start: str | None = None
    action_end: str | None = None
    action_delta: str | None = None
    location: str | None = None
    time_context: str | None = None
    camera_orientation: str | None = None
    screen_direction: str | None = None
    eyeline: str | None = None
    start_state: ContinuityStateSnapshot = field(default_factory=ContinuityStateSnapshot)
    end_state: ContinuityStateSnapshot = field(default_factory=ContinuityStateSnapshot)
    handoff_required: bool = False
    fingerprint: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Sequence:
    """An ordered set of shots intended to feel like one visual progression."""

    sequence_id: str
    sequence_type: SequenceType
    execution_strategy: SequenceExecutionStrategy
    shots: tuple[SequenceShot, ...]
    confidence: float = 1.0
    anchors: tuple[SequenceAnchor, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class FrameHandoff:
    """Auditable predecessor-frame delivery for one generated shot."""

    sequence_id: str
    from_request_id: str
    to_request_id: str
    intended_path: str | None = None
    selected_path: str | None = None
    delivered: bool = False
    dropped: bool = False
    fingerprint: str | None = None
    fallback_reason: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SequencePlan:
    """Automatic sequence direction and dependency graph for one episode."""

    sequences: tuple[Sequence, ...] = ()
    independent_clip_ids: tuple[str, ...] = ()
    handoffs: tuple[FrameHandoff, ...] = ()
    schema_version: int = 1
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SequenceQualityDecision:
    """Visual review of one boundary between two linked shots."""

    sequence_id: str
    from_request_id: str
    to_request_id: str
    status: Literal["approved", "retry", "degraded"]
    reason: str
    confidence: float = 0.0
    repair_prompt: str | None = None
    bridge_prompt: str | None = None
    attempt: int = 1
    checks: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SequenceQualityPlan:
    """Non-blocking transition QA, repairs, and selected sequence assets."""

    decisions: tuple[SequenceQualityDecision, ...] = ()
    handoffs: tuple[FrameHandoff, ...] = ()
    selected_asset_paths: dict[str, str] = field(default_factory=dict)
    status: SequenceQualityStatus = "ready"
    schema_version: int = 1
    metadata: dict[str, Any] = field(default_factory=dict)
