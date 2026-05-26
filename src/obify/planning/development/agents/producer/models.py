from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ProducerDecision:
    source_type: str
    content_type: str
    user_intent: str
    recommended_format: str
    readiness: str
    target_duration: str | None = None
    audience: str | None = None
    tone: str | None = None
    route: str = "enhance_then_script"
    production_goal: str | None = None
    risk_level: str = "low"
    truth_sensitivity: str = "low"
    source_strengths: tuple[str, ...] = ()
    source_gaps: tuple[str, ...] = ()
    must_preserve: tuple[str, ...] = ()
    development_strategy: dict[str, str] | None = None
    visual_constraints: tuple[str, ...] = ()
    audio_constraints: tuple[str, ...] = ()
    editorial_priorities: tuple[str, ...] = ()
