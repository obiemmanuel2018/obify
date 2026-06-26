from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


ResearchNeed = Literal["none", "quick", "standard", "deep"]


@dataclass(frozen=True)
class ProductionBrief:
    """Producer-level strategy for the video before scripting begins."""

    title: str
    premise: str
    audience: str | None = None
    hook: str | None = None
    format: str | None = None
    tone: str | None = None
    target_duration_sec: float | None = None
    research_need: ResearchNeed = "none"
    story_arc: tuple[str, ...] = ()
    source_constraints: tuple[str, ...] = ()
    visual_style: str | None = None
    template_strategy: str | None = None
    risks: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
