"""Auditable creative-quality decisions for generated visual assets."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


VisualQualityStatus = Literal["approved", "retry", "blocked", "needs_human_review"]


@dataclass(frozen=True)
class VisualQualityDecision:
    asset_id: str
    status: VisualQualityStatus
    reason: str
    repair_prompt: str | None = None
    hard_constraint_misses: tuple[str, ...] = ()
    metadata: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class VisualQualityPlan:
    decisions: tuple[VisualQualityDecision, ...] = ()
    metadata: dict[str, object] = field(default_factory=dict)
