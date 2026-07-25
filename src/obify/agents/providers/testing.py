from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from obify.agents.base import AgentMedia, AgentRole
from obify.agents.providers.role_agent import ModelClient


@dataclass
class FakeModelClient(ModelClient):
    """Test-only provider client that records calls and returns a fixed response."""

    response: Any = field(default_factory=dict)
    calls: list[dict[str, Any]] = field(default_factory=list)

    def run(
        self,
        *,
        role: AgentRole,
        model: str,
        prompt: str,
        instructions: str,
        temperature: float,
        output_model: type[Any] | None = None,
        output_schema: dict[str, Any] | None = None,
        media: tuple[AgentMedia, ...] = (),
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "role": role,
                "model": model,
                "prompt": prompt,
                "instructions": instructions,
                "temperature": temperature,
                "output_model": output_model,
                "output_schema": output_schema,
                "media": media,
            }
        )
        return self.response
