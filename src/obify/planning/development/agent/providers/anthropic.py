from __future__ import annotations

import asyncio
import importlib.metadata
import os
from typing import Any, Callable

from obify.core.settings import PlanningSettings
from obify.planning.development.agent.base import (
    StoryDevelopmentAgentError,
    StoryDevelopmentReadinessIssue,
)
from obify.planning.development.agent.prompts import system_prompt
from obify.planning.development.agent.schema import developed_script_output_schema
from obify.planning.development.models import StoryDevelopmentRequest


class AnthropicStoryDevelopmentProvider:
    """Claude Agent SDK adapter for Obify script development."""

    def __init__(self, settings: PlanningSettings):
        self.settings = settings

    def invoke(self, current_input: dict[str, Any], request: StoryDevelopmentRequest) -> Any:
        del request
        return asyncio.run(self._invoke(current_input))

    async def _invoke(self, current_input: dict[str, Any]) -> Any:
        try:
            from claude_agent_sdk import ClaudeAgentOptions, query # type: ignore
            from claude_agent_sdk.types import StreamEvent # type: ignore
        except ImportError as exc:
            raise StoryDevelopmentAgentError(
                "claude-agent-sdk is required for planning.provider=anthropic"
            ) from exc

        options = _claude_agent_options(ClaudeAgentOptions, self.settings)
        stream_callback = current_input.get("_stream_callback")
        attempt = current_input.get("_attempt")
        structured_output: Any | None = None
        text_parts: list[str] = []
        try:
            async for message in query(prompt=current_input["input"], options=options):
                if isinstance(message, StreamEvent):
                    _handle_stream_event(message, stream_callback, attempt=attempt)
                    continue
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
        except Exception as exc:
            raise StoryDevelopmentAgentError(f"Claude Agent SDK query failed: {exc}") from exc

        if structured_output is not None:
            return {"structured_response": structured_output, "output": "\n".join(text_parts)}
        return {"output": "\n".join(text_parts)}


def check_anthropic_story_development_readiness(
    settings: PlanningSettings,
) -> list[StoryDevelopmentReadinessIssue]:
    issues: list[StoryDevelopmentReadinessIssue] = []
    if _package_version("claude-agent-sdk") is None:
        issues.append(
            StoryDevelopmentReadinessIssue(
                "error",
                "claude-agent-sdk is required for planning.provider=anthropic",
            )
        )
    if not os.environ.get(settings.api_key_env):
        issues.append(
            StoryDevelopmentReadinessIssue(
                "error",
                f"{settings.api_key_env} is required for planning.provider=anthropic",
            )
        )
    return issues


def _claude_agent_options(options_cls: Any, settings: PlanningSettings) -> Any:
    kwargs = {
        "model": settings.model,
        "system_prompt": system_prompt(),
        "output_format": {
            "type": "json_schema",
            "schema": developed_script_output_schema(),
        },
        "max_turns": 5,
        "include_partial_messages": True,
    }
    while True:
        try:
            return options_cls(**kwargs)
        except TypeError:
            if not kwargs:
                raise
            kwargs.pop(next(reversed(kwargs)))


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


def _package_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None
