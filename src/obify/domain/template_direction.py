"""Pre-generation template direction for template-aware visual composition."""

from __future__ import annotations

from dataclasses import dataclass, field

from obify.domain.templates import TemplateRenderer


@dataclass(frozen=True)
class TemplateDirection:
    scene_id: str
    template_id: str
    renderer: TemplateRenderer
    role: str | None = None
    clip_id: str | None = None
    visual_slot_ids: tuple[str, ...] = ()
    required_slot_ids: tuple[str, ...] = ()
    composition_hints: tuple[str, ...] = ()
    repeatable: bool = True


@dataclass(frozen=True)
class TemplateDirectionPlan:
    directions: tuple[TemplateDirection, ...] = ()
    metadata: dict[str, object] = field(default_factory=dict)
