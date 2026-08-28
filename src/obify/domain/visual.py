"""Typed contracts for still-first visual production planning."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


ShotGenerationAction = Literal["generate", "reuse_existing", "import"]
VisualEvidenceClass = Literal[
    "sourced_asset",
    "faithful_reconstruction",
    "explanatory_graphic",
    "metaphorical_visual",
]
PlannedVisualMediaKind = Literal["image", "video"]
VisualRole = Literal[
    "human_action",
    "proof_object",
    "environment",
    "explanatory_graphic",
    "archival_record",
    "consequence",
    "bridge",
]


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
    story_mode: Literal["documentary", "narrative"] = "documentary"
    story_arc: tuple[str, ...] = ()
    opening_state: str = ""
    evidence_turn: str = ""
    ending_state: str = ""
    role_sequence: tuple[VisualRole, ...] = ()
    recurring_motif_ids: tuple[str, ...] = ()
    continuity_rules: tuple[str, ...] = ()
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
    story_function: str = "develop"
    visual_role: VisualRole = "human_action"
    narrative_claim: str = ""
    evidence_focus: str = ""
    evidence_class: VisualEvidenceClass = "faithful_reconstruction"
    required_change: tuple[str, ...] = ()
    continuity_anchor_ids: tuple[str, ...] = ()
    planned_media_kind: PlannedVisualMediaKind = "image"
    source_clip_ids: tuple[str, ...] = ()
    transition_in: str = "cut"
    transition_out: str = "cut"
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def duration_sec(self) -> float:
        return round(self.end_sec - self.start_sec, 3)


@dataclass(frozen=True)
class VisualPlan:
    """Complete inspectable visual-production handoff for an episode."""

    bible: EpisodeVisualBible | None = None
    scenes: tuple[SceneVisualPlan, ...] = ()
    shots: tuple[ShotCard, ...] = ()
    schema_version: int = 3
    metadata: dict[str, Any] = field(default_factory=dict)
