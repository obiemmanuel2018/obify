from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class TemplateRecommendation:
    """Creative Director intent for one scene template choice."""

    scene_id: str
    preferred_template_id: str | None = None
    preferred_tags: tuple[str, ...] = ()
    avoid_template_ids: tuple[str, ...] = ()
    reason: str | None = None
    confidence: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
