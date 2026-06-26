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
