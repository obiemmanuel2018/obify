from __future__ import annotations

import asyncio
import importlib.metadata
import os
import time
from collections import deque
from typing import Any, Callable

from obify.core.settings import PlanningSettings
from obify.planning.development.providers.contracts import (
    StoryDevelopmentAgentError,
    StoryDevelopmentReadinessIssue,
)
from obify.planning.development.pipeline.artifacts import default_artifact_dir, write_stage_artifact
from obify.planning.development.pipeline.context import DevelopmentChainContext


_CLAUDE_STAGE_MAX_TURNS = 4


class AnthropicStoryDevelopmentProvider:
    """Claude Agent SDK adapter for Obify script development."""

    def __init__(self, settings: PlanningSettings):
        self.settings = settings

    def invoke_stage(self, agent_input: dict[str, Any], context: DevelopmentChainContext) -> Any:
        try:
            return asyncio.run(self._invoke(agent_input))
        except StoryDevelopmentAgentError as exc:
            artifact_path = _write_provider_error_artifact(
                agent_input,
                context,
                exc,
                model=_effective_model(self.settings, agent_input),
            )
            raise StoryDevelopmentAgentError(f"{exc}; diagnostics={artifact_path}") from exc

    async def _invoke(self, current_input: dict[str, Any]) -> Any:
        try:
            from claude_agent_sdk import ClaudeAgentOptions, query # type: ignore
            from claude_agent_sdk.types import StreamEvent # type: ignore
        except ImportError as exc:
            raise StoryDevelopmentAgentError(
                "claude-agent-sdk is required for anthropic planning models"
            ) from exc

        stream_callback = current_input.get("_stream_callback")
        attempt = current_input.get("_attempt")
        stage = current_input.get("stage") or "unknown"
        model = _effective_model(self.settings, current_input)
        max_attempts = 3
        provider_requests = 0
        for provider_attempt in range(1, max_attempts + 1):
            provider_requests += 1
            stderr_lines: deque[str] = deque(maxlen=25)
            recent_messages: deque[Any] = deque(maxlen=10)
            current_input["_stderr_callback"] = stderr_lines.append
            options = _claude_agent_options(ClaudeAgentOptions, self.settings, current_input)
            structured_output: Any | None = None
            text_parts: list[str] = []
            await _throttle_anthropic_input_tpm(current_input)
            try:
                async for message in query(prompt=current_input["input"], options=options):
                    recent_messages.append(_message_summary(message))
                    if isinstance(message, StreamEvent):
                        _handle_stream_event(message, stream_callback, attempt=attempt)
                        continue
                    if _is_error_result_message(message):
                        raise StoryDevelopmentAgentError(
                            _format_claude_error(
                                stage=stage,
                                model=model,
                                reason="Claude returned an error result",
                                result=_message_summary(message),
                                stderr_lines=stderr_lines,
                            )
                        )
                    value = getattr(message, "structured_output", None)
                    if value is not None:
                        structured_output = value
                        _emit_stream_event(
                            stream_callback,
                            {
                                "attempt": attempt,
                                "provider": "anthropic",
                                "event": "structured_output",
                            },
                        )
                    result = getattr(message, "result", None)
                    if isinstance(result, str):
                        text_parts.append(result)
                        _emit_stream_event(
                            stream_callback,
                            {
                                "attempt": attempt,
                                "provider": "anthropic",
                                "event": "result",
                                "text": result,
                            },
                        )
                    for text in _message_text_parts(message):
                        text_parts.append(text)
                        _emit_stream_event(
                            stream_callback,
                            {
                                "attempt": attempt,
                                "provider": "anthropic",
                                "event": "assistant_text",
                                "text": text,
                            },
                        )
            except StoryDevelopmentAgentError as exc:
                if provider_attempt < max_attempts and _is_rate_limit_error(str(exc)):
                    await _sleep_for_rate_limit(provider_attempt, stream_callback, attempt)
                    continue
                raise
            except Exception as exc:
                error = StoryDevelopmentAgentError(
                    _format_claude_error(
                        stage=stage,
                        model=model,
                        reason=f"Claude Agent SDK query failed: {exc}",
                        recent_messages=list(recent_messages),
                        stderr_lines=stderr_lines,
                    )
                )
                if provider_attempt < max_attempts and _is_rate_limit_error(str(error)):
                    await _sleep_for_rate_limit(provider_attempt, stream_callback, attempt)
                    continue
                raise error from exc

            if structured_output is not None:
                return {
                    "structured_response": structured_output,
                    "output": "\n".join(text_parts),
                    "_telemetry": {"provider_requests": provider_requests},
                }
            return {
                "output": "\n".join(text_parts),
                "_telemetry": {"provider_requests": provider_requests},
            }

        raise StoryDevelopmentAgentError(f"Claude stage {stage!r} failed after rate-limit retries")


def check_anthropic_story_development_readiness(
    settings: PlanningSettings,
) -> list[StoryDevelopmentReadinessIssue]:
    issues: list[StoryDevelopmentReadinessIssue] = []
    if _package_version("claude-agent-sdk") is None:
        issues.append(
            StoryDevelopmentReadinessIssue(
                "error",
                "claude-agent-sdk is required for anthropic planning models",
            )
        )
    api_key_env = settings.api_key_env_for_provider("anthropic")
    if not os.environ.get(api_key_env):
        issues.append(
            StoryDevelopmentReadinessIssue(
                "error",
                f"{api_key_env} is required for anthropic planning models",
            )
        )
    return issues


def _claude_agent_options(options_cls: Any, settings: PlanningSettings, agent_input: dict[str, Any] | None = None) -> Any:
    system = (agent_input or {}).get("system")
    stderr = (agent_input or {}).get("_stderr_callback")
    max_tokens = _effective_max_tokens(settings, agent_input or {})
    kwargs = {
        "model": _effective_model(settings, agent_input or {}),
        "system_prompt": system if isinstance(system, str) and system.strip() else None,
        "max_turns": _CLAUDE_STAGE_MAX_TURNS,
        "include_partial_messages": True,
        "output_format": {
            "type": "json_schema",
            "schema": _stage_response_schema(agent_input),
        },
        "stderr": stderr if callable(stderr) else None,
        "max_output_tokens": max_tokens,
    }
    kwargs = {key: value for key, value in kwargs.items() if value is not None}
    while True:
        try:
            return options_cls(**kwargs)
        except TypeError:
            if not kwargs:
                raise
            kwargs.pop(next(reversed(kwargs)))


def _effective_max_tokens(settings: PlanningSettings, agent_input: dict[str, Any]) -> int | None:
    value = agent_input.get("settings", {}).get("max_tokens")
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return settings.max_tokens


def _effective_model(settings: PlanningSettings, agent_input: dict[str, Any]) -> str:
    value = agent_input.get("settings", {}).get("model")
    if isinstance(value, str) and value.strip():
        return value.strip()
    stage = agent_input.get("stage")
    if isinstance(stage, str):
        return settings.model_for_stage(stage)
    return settings.model


def _handle_stream_event(
    message: Any,
    stream_callback: Callable[[dict[str, Any]], None] | None,
    *,
    attempt: Any,
) -> None:
    event = getattr(message, "event", None)
    if not isinstance(event, dict):
        return
    event_type = event.get("type")
    payload: dict[str, Any] = {
        "attempt": attempt,
        "provider": "anthropic",
        "event": event_type,
    }

    if event_type == "content_block_start":
        content_block = event.get("content_block", {})
        if isinstance(content_block, dict):
            payload["block_type"] = content_block.get("type")
            if content_block.get("type") == "tool_use":
                payload["tool"] = content_block.get("name")

    elif event_type == "content_block_delta":
        delta = event.get("delta", {})
        if isinstance(delta, dict):
            payload["delta_type"] = delta.get("type")
            if delta.get("type") == "text_delta":
                payload["text"] = delta.get("text", "")
            elif delta.get("type") == "input_json_delta":
                payload["partial_json"] = delta.get("partial_json", "")

    elif event_type == "message_delta":
        delta = event.get("delta", {})
        if isinstance(delta, dict):
            payload["stop_reason"] = delta.get("stop_reason")

    _emit_stream_event(stream_callback, payload)


def _emit_stream_event(
    stream_callback: Callable[[dict[str, Any]], None] | None,
    payload: dict[str, Any],
) -> None:
    if stream_callback is None:
        return
    try:
        stream_callback(payload)
    except Exception:
        pass


_ANTHROPIC_INPUT_TPM = 30_000
_ANTHROPIC_LAST_REQUEST_AT = 0.0


async def _throttle_anthropic_input_tpm(agent_input: dict[str, Any]) -> None:
    global _ANTHROPIC_LAST_REQUEST_AT
    prompt = str(agent_input.get("input") or "") + str(agent_input.get("system") or "")
    estimated_tokens = max(1, len(prompt) // 4)
    required_spacing = min(65.0, (estimated_tokens / _ANTHROPIC_INPUT_TPM) * 60.0 + 2.0)
    now = time.monotonic()
    wait = required_spacing - (now - _ANTHROPIC_LAST_REQUEST_AT)
    if wait > 0:
        await asyncio.sleep(wait)
    _ANTHROPIC_LAST_REQUEST_AT = time.monotonic()


async def _sleep_for_rate_limit(
    provider_attempt: int,
    stream_callback: Callable[[dict[str, Any]], None] | None,
    attempt: Any,
) -> None:
    wait = 65.0 * provider_attempt
    _emit_stream_event(
        stream_callback,
        {
            "attempt": attempt,
            "provider": "anthropic",
            "event": "rate_limit_retry",
            "wait_seconds": wait,
        },
    )
    await asyncio.sleep(wait)


def _is_rate_limit_error(message: str) -> bool:
    text = message.lower()
    return "429" in text or "rate limit" in text or "tokens per minute" in text


def _message_text_parts(message: Any) -> list[str]:
    content = getattr(message, "content", None)
    if isinstance(content, str):
        return [content]
    if not isinstance(content, list):
        return []
    parts: list[str] = []
    for block in content:
        text = getattr(block, "text", None)
        if isinstance(text, str):
            parts.append(text)
        elif isinstance(block, dict) and isinstance(block.get("text"), str):
            parts.append(block["text"])
    return parts


def _stage_response_schema(agent_input: dict[str, Any] | None) -> dict[str, Any]:
    stage = (agent_input or {}).get("stage")
    stage_const = stage if isinstance(stage, str) and stage.strip() else None
    stage_schema: dict[str, Any] = {"type": "string"}
    if stage_const:
        stage_schema["const"] = stage_const
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["stage", "summary", "data"],
        "properties": {
            "stage": stage_schema,
            "summary": {
                "type": "string",
                "description": "Short production summary of what this stage decided.",
            },
            "data": {
                "type": "object",
                "description": "Stage-specific output data matching the requested stage contract.",
                "additionalProperties": True,
            },
        },
    }


def _is_error_result_message(message: Any) -> bool:
    if isinstance(message, dict):
        return message.get("type") == "result" and bool(message.get("is_error"))
    return getattr(message, "type", None) == "result" and bool(getattr(message, "is_error", False))


def _message_summary(message: Any) -> Any:
    if isinstance(message, dict):
        return _trim_payload(message)
    summary: dict[str, Any] = {"class": type(message).__name__}
    for attr in ("type", "subtype", "is_error", "errors", "result", "session_id", "stop_reason"):
        value = getattr(message, attr, None)
        if value is not None:
            summary[attr] = value
    content = getattr(message, "content", None)
    if content is not None:
        summary["content"] = content
    return _trim_payload(summary)


def _trim_payload(value: Any, *, limit: int = 2000) -> Any:
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "...<truncated>"
    if isinstance(value, list):
        return [_trim_payload(item, limit=limit) for item in value[:20]]
    if isinstance(value, dict):
        return {str(key): _trim_payload(item, limit=limit) for key, item in value.items()}
    return value


def _format_claude_error(
    *,
    stage: Any,
    model: str,
    reason: str,
    result: Any | None = None,
    recent_messages: list[Any] | None = None,
    stderr_lines: deque[str] | list[str] | None = None,
) -> str:
    parts = [
        f"Claude stage {stage!r} failed",
        f"model={model}",
        reason,
    ]
    stderr = list(stderr_lines or ())
    if result is not None:
        parts.append(f"result={result}")
    if stderr:
        parts.append("stderr=" + " | ".join(stderr[-5:]))
    if recent_messages:
        parts.append(f"recent_messages={recent_messages[-3:]}")
    return "; ".join(parts)


def _write_provider_error_artifact(
    agent_input: dict[str, Any],
    context: DevelopmentChainContext,
    exc: StoryDevelopmentAgentError,
    *,
    model: str,
) -> str:
    stage = str(agent_input.get("stage") or "unknown")
    cache_dir = default_artifact_dir(context.request.path)
    filename = f"{stage.replace('_', '-')}.provider-error.json"
    payload = {
        "stage": stage,
        "provider": "anthropic",
        "model": model,
        "error": str(exc),
        "prompt_preview": _trim_payload(agent_input.get("input", "")),
    }
    write_stage_artifact(cache_dir, filename, payload)
    return str(cache_dir / filename)


def _package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None
