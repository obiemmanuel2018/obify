from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from typing import Any

from obify.agents.base import AgentMedia, AgentRole
from obify.agents.providers.base import AgentProviderError, ProviderBackedCreativeAgent, parse_json_response


class AnthropicAgentProviderError(AgentProviderError):
    """Raised when the Anthropic agent provider cannot run."""


@dataclass(frozen=True)
class AnthropicAgentProviderClient:
    """Claude Agent SDK transport for Obify creative agents."""

    api_key: str | None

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
        if not self.api_key:
            raise AnthropicAgentProviderError("missing Anthropic API key in settings.yaml")
        try:
            from claude_agent_sdk import ClaudeAgentOptions, query
        except ImportError as exc:
            raise AnthropicAgentProviderError(
                "Claude Agent SDK is not installed. Install the 'agents' optional dependencies."
            ) from exc

        previous_key = _set_env("ANTHROPIC_API_KEY", self.api_key)
        try:
            options_kwargs: dict[str, Any] = {
                "system_prompt": instructions,
                "model": model,
                "max_turns": 2 if output_schema is not None else 1,
            }
            if output_schema is not None:
                options_kwargs["output_format"] = {
                    "type": "json_schema",
                    "schema": output_schema,
                }
            options = ClaudeAgentOptions(**options_kwargs)
            output = asyncio.run(_run_query(query=query, prompt=prompt, options=options))
        except Exception as exc:  # pragma: no cover - exercised by provider integration tests.
            raise AnthropicAgentProviderError(f"Anthropic agent provider failed for {role}: {exc}") from exc
        finally:
            _restore_env("ANTHROPIC_API_KEY", previous_key)

        return parse_json_response(output, provider="anthropic")


@dataclass(frozen=True)
class AnthropicCreativeAgent(ProviderBackedCreativeAgent):
    """Anthropic-backed creative agent."""

    provider: str = "anthropic"
    name: str = "anthropic_creative_agent"


async def _run_query(*, query, prompt: str, options) -> object:
    chunks: list[str] = []
    async for message in query(prompt=prompt, options=options):
        structured = getattr(message, "structured_output", None)
        if structured is not None:
            return structured
        if isinstance(message, dict) and message.get("structured_output") is not None:
            return message["structured_output"]
        text = getattr(message, "text", None)
        if isinstance(text, str):
            chunks.append(text)
            continue
        content = getattr(message, "content", None)
        if isinstance(content, str):
            chunks.append(content)
        elif isinstance(content, list):
            chunks.extend(_text_from_content(item) for item in content)
    return "".join(chunk for chunk in chunks if chunk)


def _text_from_content(item: object) -> str:
    text = getattr(item, "text", None)
    if isinstance(text, str):
        return text
    if isinstance(item, dict) and isinstance(item.get("text"), str):
        return item["text"]
    return ""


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
