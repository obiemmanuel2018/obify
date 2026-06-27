from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


TemplateRenderer = Literal["ffmpeg", "after_effects", "remotion", "static"]
TemplateScope = Literal["episode", "scene", "beat", "overlay"]
TemplateSlotKind = Literal["text", "image", "video", "audio", "color", "data"]


@dataclass(frozen=True)
class TemplateSlot:
    """A fillable slot exposed by a template adapter."""

    slot_id: str
    kind: TemplateSlotKind
    label: str | None = None
    required: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TemplateSlotFill:
    """One piece of content assigned to one template slot."""

    slot_id: str
    kind: TemplateSlotKind
    value: str
    asset_id: str | None = None
    confidence: float | None = None


@dataclass(frozen=True)
class TemplateAssignment:
    """A template choice for one scene or clip."""

    assignment_id: str
    scene_id: str | None
    template_id: str
    renderer: TemplateRenderer
    scope: TemplateScope = "scene"
    beat_id: str | None = None
    slot_fills: tuple[TemplateSlotFill, ...] = ()
    reason: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TemplatePlan:
    """Template choices for the whole episode."""

    assignments: tuple[TemplateAssignment, ...] = ()
    fallback_renderer: TemplateRenderer = "ffmpeg"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TemplateTimingSlotFill:
    """One voice-timed fill for one template slot inside a render chunk."""

    slot_id: str
    kind: TemplateSlotKind
    value: str
    asset_id: str | None = None
    clip_id: str | None = None
    voice_start_sec: float | None = None
    voice_end_sec: float | None = None
    template_start_sec: float | None = None
    template_end_sec: float | None = None
    confidence: float | None = None


@dataclass(frozen=True)
class TemplateTimingChunk:
    """One template render unit aligned to a voiceover span."""

    chunk_id: str
    scene_id: str
    template_id: str
    renderer: TemplateRenderer
    assignment_id: str
    render_comp: str | None
    start_sec: float
    end_sec: float
    slot_fills: tuple[TemplateTimingSlotFill, ...] = ()
    clip_ids: tuple[str, ...] = ()
    repeat_index: int = 1
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def duration_sec(self) -> float:
        return max(0.0, self.end_sec - self.start_sec)


@dataclass(frozen=True)
class TemplateTimingPlan:
    """Voice-owned timing map for template render chunks."""

    chunks: tuple[TemplateTimingChunk, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
