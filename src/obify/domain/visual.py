"""Typed contracts for still-first visual production planning."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


VisualAnchorKind = Literal["character", "look", "location", "prop"]
VisualAnchorStatus = Literal["planned", "ready", "stale", "failed"]
ShotGenerationAction = Literal["generate", "reuse_existing", "import"]


@dataclass(frozen=True)
class EpisodeVisualBible:
    """Episode-wide rules that make independently generated shots feel related."""

    medium: str
    palette: str
    lighting: str
    camera_language: str
    composition_rules: tuple[str, ...]
    edit_rhythm: str
    evidence_treatment: str
    text_treatment: str
    prohibited_styles: tuple[str, ...] = ()
    recurring_location_ids: tuple[str, ...] = ()
    recurring_prop_ids: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SceneVisualPlan:
    """The visual job and continuity state for one story scene."""

    scene_id: str
    objective: str
    mood: str
    location_id: str
    time_context: str
    visual_progression: tuple[str, ...]
    transition_in: str
    transition_out: str
    character_look_ids: tuple[str, ...] = ()
    required_anchor_ids: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ShotCard:
    """Provider-independent production instruction for one timed clip."""

    shot_id: str
    clip_id: str
    scene_id: str
    start_sec: float
    end_sec: float
    purpose: str
    subject: str
    action: str
    shot_size: str
    camera_angle: str
    composition: str
    transition: str
    motion_treatment: str
    prompt: str
    negative_constraints: tuple[str, ...] = ()
    character_ids: tuple[str, ...] = ()
    look_ids: tuple[str, ...] = ()
    location_id: str | None = None
    prop_ids: tuple[str, ...] = ()
    required_anchor_ids: tuple[str, ...] = ()
    source_ids: tuple[str, ...] = ()
    generation_action: ShotGenerationAction = "generate"
    source_path: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def duration_sec(self) -> float:
        return round(self.end_sec - self.start_sec, 3)


@dataclass(frozen=True)
class ProductionAnchor:
    """Fingerprintable visual reference used by one or more shot cards."""

    anchor_id: str
    kind: VisualAnchorKind
    subject_id: str
    prompt: str
    dependency_ids: tuple[str, ...] = ()
    required_by_shot_ids: tuple[str, ...] = ()
    path: str | None = None
    fingerprint: str | None = None
    status: VisualAnchorStatus = "planned"
    revision: int = 1
    provider: str | None = None
    model: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProductionAnchorPlan:
    """All canonical character, look, location, and prop anchors for an episode."""

    anchors: tuple[ProductionAnchor, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def get(self, anchor_id: str) -> ProductionAnchor | None:
        return next((item for item in self.anchors if item.anchor_id == anchor_id), None)


@dataclass(frozen=True)
class VisualPlan:
    """Complete inspectable visual-production handoff for an episode."""

    bible: EpisodeVisualBible | None = None
    scenes: tuple[SceneVisualPlan, ...] = ()
    shots: tuple[ShotCard, ...] = ()
    anchors: ProductionAnchorPlan = field(default_factory=ProductionAnchorPlan)
    schema_version: int = 1
    metadata: dict[str, Any] = field(default_factory=dict)