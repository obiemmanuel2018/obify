from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from obify.agents.base import AgentInput, AgentResult


@dataclass(frozen=True)
class ConfiguredCreativeDirectorAgent:
    """Deterministic Creative Director agent backed by project configuration."""

    recommendations: dict[str, dict[str, Any]]
    name: str = "configured_creative_director"
    role: str = "creative_director"

    def run(self, inputs: AgentInput) -> AgentResult:
        scene_id = str(inputs.context.get("scene_id") or "")
        intent = dict(self.recommendations.get(scene_id) or {})
        if not intent:
            return AgentResult(metadata={"source": "config"})
        return (
            AgentResult(intent=intent, confidence=_confidence(intent), metadata={"source": "config"})
            .with_message("Configured template recommendation loaded.", code="template.recommendation.config")
        )


def _confidence(intent: dict[str, Any]) -> float | None:
    value = intent.get("confidence")
    if isinstance(value, (int, float)):
        return float(value)
    return None
