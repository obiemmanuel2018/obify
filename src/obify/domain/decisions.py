from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


AssetDecisionKind = Literal["reuse", "import", "cache", "generate", "repair", "blocked"]


@dataclass(frozen=True)
class AssetDecision:
    """Why one asset request should be reused, imported, generated, repaired, or blocked."""

    decision_id: str
    request_id: str
    kind: AssetDecisionKind
    asset_kind: str
    reason: str
    scene_id: str | None = None
    clip_id: str | None = None
    source_path: str | None = None
    provider: str | None = None
    estimated_cost: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AssetDecisionPlan:
    """Episode-level asset decision record before paid generation."""

    decisions: tuple[AssetDecision, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TemplateUsage:
    """Template use at scene or clip level, independent of renderer execution."""

    usage_id: str
    template_id: str
    renderer: str
    scene_id: str | None = None
    clip_id: str | None = None
    role: str | None = None
    slot_ids: tuple[str, ...] = ()
    reason: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TemplateUsagePlan:
    """Renderer-neutral template usage plan for the episode."""

    usages: tuple[TemplateUsage, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
