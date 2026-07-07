from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from obify.agents.base import AgentRole
from obify.agents.providers.base import AgentProviderError, ProviderBackedCreativeAgent, parse_json_response


class OpenAIAgentProviderError(AgentProviderError):
    """Raised when the OpenAI agent provider cannot run."""


@dataclass(frozen=True)
class OpenAIAgentProviderClient:
    """OpenAI Agents SDK transport for Obify creative agents."""

    api_key: str | None
    base_url: str | None = None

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
    ) -> dict[str, Any]:
        if not self.api_key:
            raise OpenAIAgentProviderError("missing OpenAI API key in settings.yaml")
        try:
            from agents import Agent, AgentOutputSchema, ModelSettings, Runner
        except ImportError as exc:
            raise OpenAIAgentProviderError(
                "OpenAI Agents SDK is not installed. Install the 'agents' optional dependencies."
            ) from exc

        previous_key = _set_env("OPENAI_API_KEY", self.api_key)
        previous_base_url = _set_env("OPENAI_BASE_URL", self.base_url)
        try:
            agent_kwargs: dict[str, Any] = {
                "name": f"obify_{role}",
                "instructions": instructions,
                "model": model,
                "model_settings": ModelSettings(temperature=temperature),
            }
            if output_model is not None:
                agent_kwargs["output_type"] = AgentOutputSchema(output_model, strict_json_schema=False)
            agent = Agent(**agent_kwargs)
            result = Runner.run_sync(agent, prompt)
        except Exception as exc:  # pragma: no cover - exercised by provider integration tests.
            raise OpenAIAgentProviderError(f"OpenAI agent provider failed for {role}: {exc}") from exc
        finally:
            _restore_env("OPENAI_API_KEY", previous_key)
            _restore_env("OPENAI_BASE_URL", previous_base_url)

        return parse_json_response(getattr(result, "final_output", result), provider="openai")


@dataclass(frozen=True)
class OpenAICreativeAgent(ProviderBackedCreativeAgent):
    """OpenAI-backed creative agent."""

    provider: str = "openai"
    name: str = "openai_creative_agent"


def _set_env(name: str, value: str | None) -> str | None:
    previous = os.environ.get(name)
    if value:
        os.environ[name] = value
    return previous


def _restore_env(name: str, previous: str | None) -> None:
    if previous is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = previous
