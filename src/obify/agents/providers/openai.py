from __future__ import annotations

import base64
import mimetypes
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obify.agents.base import AgentMedia, AgentRole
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
        media: tuple[AgentMedia, ...] = (),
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
            }
            if _supports_temperature(model):
                agent_kwargs["model_settings"] = ModelSettings(temperature=temperature)
            if output_model is not None:
                agent_kwargs["output_type"] = AgentOutputSchema(output_model, strict_json_schema=False)
            agent = Agent(**agent_kwargs)
            result = _run_with_structured_retry(
                Runner,
                agent,
                prompt,
                media=media,
                allow_retry=output_model is not None,
            )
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


def _supports_temperature(model: str) -> bool:
    normalized = model.strip().lower()
    return not normalized.startswith(("gpt-5", "o1", "o3", "o4"))


def _runner_input(prompt: str, *, media: tuple[AgentMedia, ...]) -> str | list[dict[str, Any]]:
    if not media:
        return prompt
    content: list[dict[str, Any]] = [{"type": "input_text", "text": prompt}]
    for item in media:
        if item.kind != "image":
            raise OpenAIAgentProviderError(f"unsupported OpenAI agent media kind: {item.kind}")
        label = f"Attached image: {item.label}" if item.label else "Attached image"
        content.append({"type": "input_text", "text": label})
        content.append({"type": "input_image", "image_url": _image_data_url(item)})
    return [{"role": "user", "content": content}]


def _run_with_structured_retry(
    runner: Any,
    agent: Any,
    prompt: str,
    *,
    media: tuple[AgentMedia, ...],
    allow_retry: bool,
) -> Any:
    current_prompt = prompt
    for attempt in range(2):
        try:
            return runner.run_sync(agent, _runner_input(current_prompt, media=media))
        except Exception as exc:
            if not allow_retry or attempt > 0 or exc.__class__.__name__ != "ModelBehaviorError":
                raise
            current_prompt = _structured_retry_prompt(prompt, exc)
    raise AssertionError("unreachable structured retry state")


def _structured_retry_prompt(prompt: str, error: Exception) -> str:
    return (
        f"{prompt}\n\n"
        "The previous response failed the native structured-output schema validation. "
        "Return a corrected response that satisfies the exact schema and enum values. "
        f"Validation error: {error}"
    )


def _image_data_url(media: AgentMedia) -> str:
    path = Path(media.path)
    if not path.exists() or not path.is_file():
        raise OpenAIAgentProviderError(f"OpenAI agent image media does not exist: {media.path}")
    mime_type = media.mime_type or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    if not mime_type.startswith("image/"):
        raise OpenAIAgentProviderError(f"OpenAI agent media must be an image: {media.path}")
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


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
