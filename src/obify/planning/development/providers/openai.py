from __future__ import annotations

import asyncio
import importlib.metadata
import os
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from obify.core.settings import PlanningSettings
from obify.planning.development.pipeline.artifacts import default_artifact_dir, write_stage_artifact
from obify.planning.development.pipeline.context import DevelopmentChainContext
from obify.planning.development.providers.contracts import (
    StoryDevelopmentAgentError,
    StoryDevelopmentReadinessIssue,
)


class OpenAIStageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage: str
    summary: str
    data: dict[str, Any] = Field(default_factory=dict)


class OpenAIStoryDevelopmentProvider:
    """OpenAI Agents SDK adapter for Obify script development stages."""

    def __init__(self, settings: PlanningSettings):
        self.settings = settings

    def invoke_stage(self, agent_input: dict[str, Any], context: DevelopmentChainContext) -> Any:
        try:
            return self._invoke(agent_input)
        except StoryDevelopmentAgentError as exc:
            artifact_path = _write_provider_error_artifact(agent_input, context, exc)
            raise StoryDevelopmentAgentError(f"{exc}; diagnostics={artifact_path}") from exc

    def _invoke(self, agent_input: dict[str, Any]) -> Any:
        try:
            from agents import Agent, Runner  # type: ignore
        except ImportError as exc:
            raise StoryDevelopmentAgentError(
                "openai-agents is required for planning.provider=openai"
            ) from exc

        stage = str(agent_input.get("stage") or "unknown")
        stream_callback = agent_input.get("_stream_callback")
        _emit_stream_event(
            stream_callback,
            {
                "provider": "openai",
                "model": self.settings.model,
                "event": "stage_start",
                "stage": stage,
            },
        )
        agent = _openai_agent(Agent, self.settings, agent_input)
        try:
            result = _run_openai_agent(Runner, agent, str(agent_input["input"]))
        except Exception as exc:
            raise StoryDevelopmentAgentError(
                f"OpenAI stage {stage!r} failed; model={self.settings.model}; "
                f"OpenAI Agents SDK run failed: {exc}"
            ) from exc
        final_output = _final_output(result)
        _emit_stream_event(
            stream_callback,
            {
                "provider": "openai",
                "model": self.settings.model,
                "event": "stage_result",
                "stage": stage,
            },
        )
        if isinstance(final_output, OpenAIStageResponse):
            return {"structured_response": final_output}
        if hasattr(final_output, "model_dump_json"):
            return {"structured_response": final_output}
        if isinstance(final_output, dict):
            return {"structured_response": final_output}
        if isinstance(final_output, str):
            return {"output": final_output}
        return {"output": str(final_output)}


def check_openai_story_development_readiness(
    settings: PlanningSettings,
) -> list[StoryDevelopmentReadinessIssue]:
    issues: list[StoryDevelopmentReadinessIssue] = []
    if _package_version("openai-agents") is None:
        issues.append(
            StoryDevelopmentReadinessIssue(
                "error",
                "openai-agents is required for planning.provider=openai",
            )
        )
    if not os.environ.get(settings.api_key_env):
        issues.append(
            StoryDevelopmentReadinessIssue(
                "error",
                f"{settings.api_key_env} is required for planning.provider=openai",
            )
        )
    return issues


def _openai_agent(
    agent_cls: Any,
    settings: PlanningSettings,
    agent_input: dict[str, Any],
    output_schema_cls: Any | None = None,
    model_settings_cls: Any | None = None,
) -> Any:
    stage = str(agent_input.get("stage") or "stage")
    system = agent_input.get("system")
    instructions = system if isinstance(system, str) and system.strip() else (
        "You are an Obify script-development stage agent. Return the requested "
        "stage envelope exactly."
    )
    kwargs = {
        "name": f"obify-{stage.replace('_', '-')}",
        "instructions": instructions,
        "model": settings.model,
        "output_type": _openai_output_type(output_schema_cls),
    }
    max_tokens = _effective_max_tokens(settings, agent_input)
    model_settings = _openai_model_settings(model_settings_cls, max_tokens)
    if model_settings is not None:
        kwargs["model_settings"] = model_settings
    while True:
        try:
            return agent_cls(**kwargs)
        except TypeError:
            if not kwargs:
                raise
            kwargs.pop(next(reversed(kwargs)))


def _openai_output_type(output_schema_cls: Any | None = None) -> Any:
    if output_schema_cls is None:
        try:
            from agents import AgentOutputSchema  # type: ignore
        except ImportError:
            return OpenAIStageResponse
        output_schema_cls = AgentOutputSchema
    try:
        return output_schema_cls(OpenAIStageResponse, strict_json_schema=False)
    except TypeError:
        return OpenAIStageResponse


def _openai_model_settings(model_settings_cls: Any | None, max_tokens: int | None) -> Any | None:
    if max_tokens is None:
        return None
    if model_settings_cls is None:
        try:
            from agents import ModelSettings  # type: ignore
        except ImportError:
            return None
        model_settings_cls = ModelSettings
    for kwargs in ({"max_tokens": max_tokens}, {"max_output_tokens": max_tokens}):
        try:
            return model_settings_cls(**kwargs)
        except TypeError:
            continue
    return None


def _effective_max_tokens(settings: PlanningSettings, agent_input: dict[str, Any]) -> int | None:
    value = agent_input.get("settings", {}).get("max_tokens")
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    stage = agent_input.get("stage")
    if isinstance(stage, str):
        return settings.max_tokens_for_stage(stage)
    return settings.max_tokens


def _run_openai_agent(runner_cls: Any, agent: Any, prompt: str) -> Any:
    run_sync = getattr(runner_cls, "run_sync", None)
    if callable(run_sync):
        try:
            return run_sync(agent, input=prompt)
        except TypeError:
            return run_sync(agent, prompt)

    run = getattr(runner_cls, "run", None)
    if not callable(run):
        raise StoryDevelopmentAgentError("OpenAI Agents SDK Runner has no run method")

    async def _run_async() -> Any:
        try:
            return await run(agent, input=prompt)
        except TypeError:
            return await run(agent, prompt)

    return asyncio.run(_run_async())


def _final_output(result: Any) -> Any:
    if hasattr(result, "final_output"):
        return result.final_output
    if hasattr(result, "output"):
        return result.output
    return result


def _emit_stream_event(stream_callback: Any, payload: dict[str, Any]) -> None:
    if stream_callback is None:
        return
    try:
        stream_callback(payload)
    except Exception:
        pass


def _write_provider_error_artifact(
    agent_input: dict[str, Any],
    context: DevelopmentChainContext,
    exc: StoryDevelopmentAgentError,
) -> str:
    stage = str(agent_input.get("stage") or "unknown")
    cache_dir = default_artifact_dir(context.request.path)
    filename = f"{stage.replace('_', '-')}.provider-error.json"
    payload = {
        "stage": stage,
        "provider": "openai",
        "model": context.request.frontmatter.get("development_model")
        or agent_input.get("settings", {}).get("model"),
        "error": str(exc),
        "prompt_preview": _trim_payload(agent_input.get("input", "")),
    }
    write_stage_artifact(cache_dir, filename, payload)
    return str(cache_dir / filename)


def _trim_payload(value: Any, *, limit: int = 2000) -> Any:
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "...<truncated>"
    if isinstance(value, list):
        return [_trim_payload(item, limit=limit) for item in value[:20]]
    if isinstance(value, dict):
        return {str(key): _trim_payload(item, limit=limit) for key, item in value.items()}
    return value


def _package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None
