from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class RetentionSceneBeat:
    """Audience-retention job for one scene or editorial beat."""

    beat_id: str
    role: str
    viewer_question: str
    tension: str
    transition_hook: str
    devices: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RetentionPlan:
    """Psychological retention spine for one episode."""

    core_question: str
    opening_hook: str
    viewer_implication: str
    reveal_ladder: tuple[str, ...] = ()
    scene_beats: tuple[RetentionSceneBeat, ...] = ()
    closing_payoff: str | None = None
    direct_address_guidance: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
