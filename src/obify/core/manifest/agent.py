from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Callable

from pydantic import BaseModel, ValidationError

from obify.core.settings import Settings, agent_api_key_from_env


StatusCallback = Callable[[str], None]
UsageCallback = Callable[["TokenUsage"], None]

_MAX_AGENT_ATTEMPTS = 2


class ManifestAgentError(RuntimeError):
    pass


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None

    def normalised(self) -> "TokenUsage":
        total = self.total_tokens
        if total is None and self.input_tokens is not None and self.output_tokens is not None:
            total = self.input_tokens + self.output_tokens
        return TokenUsage(
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            total_tokens=total,
        )


def call_typed_tool_agent(
    *,
    system_prompt: str,
    user_message: str,
    tool_name: str,
    tool_description: str,
    response_model: type[BaseModel],
    settings: Settings,
    status_cb: StatusCallback | None = None,
    usage_cb: UsageCallback | None = None,
) -> BaseModel:
    """Call a LangChain model and validate its structured response.

    The public name keeps the old "tool agent" contract for the manifest
    pipeline, but the implementation now delegates provider handling to
    LangChain. `tool_name` and `tool_description` remain part of the signature
    so callers do not need to care which backend is used.
    """
    model_id = normalise_model_identifier(settings.agent.model)
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": _stage_user_message(user_message, tool_name, tool_description)},
    ]
    last_validation_summary: str | None = None

    env_restore = _prepare_provider_api_key(
        model_id,
        agent_api_key_from_env(model_id, settings.agent.api_key_env),
    )
    try:
        for attempt in range(1, _MAX_AGENT_ATTEMPTS + 1):
            if status_cb is not None:
                if attempt == 1:
                    status_cb(f"calling Agent for {tool_name} ({model_id})")
                else:
                    status_cb(f"retrying {tool_name}: {last_validation_summary}")
            try:
                result = _invoke_langchain_agent(
                    model_id=model_id,
                    messages=messages,
                    response_model=response_model,
                )
                structured = _validate_structured_response(result, response_model)
                usage = extract_token_usage(result)
                if usage_cb is not None and usage is not None:
                    usage_cb(usage)
                return structured
            except ManifestAgentError as exc:
                if not _is_retryable_structured_output_error(exc):
                    raise
                last_validation_summary = _summarise_agent_error(exc)
            except ValidationError as exc:
                last_validation_summary = summarise_validation_error(exc)
            messages.append({
                "role": "user",
                "content": (
                    f"The previous structured response for `{tool_name}` failed "
                    f"validation or parsing:\n{last_validation_summary}\n\n"
                    f"Return a corrected structured response only."
                ),
            })
    finally:
        _restore_provider_api_key(env_restore)

    raise ManifestAgentError(
        f"{tool_name} did not validate after {_MAX_AGENT_ATTEMPTS} attempts: "
        f"{last_validation_summary}"
    )


def _stage_user_message(
    user_message: str,
    tool_name: str,
    tool_description: str,
) -> str:
    return "\n\n".join([
        user_message,
        f"Structured response target: `{tool_name}`.",
        tool_description,
    ])


def _invoke_langchain_agent(
    *,
    model_id: str,
    messages: list[dict],
    response_model: type[BaseModel],
):
    try:
        from langchain.agents import create_agent
    except ImportError as exc:
        raise ManifestAgentError(
            "LangChain packages are required for manifest generation. "
            "Install langchain, langchain-openai, and langchain-anthropic."
        ) from exc

    try:
        agent = create_agent(
            model=model_id,
            tools=[],
            response_format=response_model,
        )
        return agent.invoke({"messages": messages})
    except Exception as exc:
        raise ManifestAgentError(f"Agent call failed: {exc}") from exc


def _is_retryable_structured_output_error(exc: ManifestAgentError) -> bool:
    message = _exception_chain_text(exc).lower()
    retryable_markers = (
        "failed to parse structured output",
        "structured output",
        "extra data",
        "expecting value",
        "unexpected end of data",
        "json",
    )
    return any(marker in message for marker in retryable_markers)


def _summarise_agent_error(exc: ManifestAgentError) -> str:
    message = _exception_chain_text(exc).strip()
    return message or "structured response parsing failed"


def _exception_chain_text(exc: BaseException) -> str:
    parts = [str(exc)]
    cause = exc.__cause__
    while cause is not None and cause not in parts:
        text = str(cause)
        if text:
            parts.append(text)
        cause = cause.__cause__
    return " | ".join(part for part in parts if part)


def _validate_structured_response(result, response_model: type[BaseModel]) -> BaseModel:
    if isinstance(result, dict):
        structured = result.get("structured_response")
    else:
        structured = getattr(result, "structured_response", None)
    if structured is None:
        raise ManifestAgentError("Agent returned no structured_response")
    if isinstance(structured, response_model):
        return structured
    return response_model.model_validate(structured)


def extract_token_usage(result) -> TokenUsage | None:
    usage = _find_token_usage_payload(result)
    if usage is None:
        return None

    input_tokens = _first_int(
        usage,
        "input_tokens",
        "prompt_tokens",
        "input_token_count",
        "prompt_token_count",
    )
    output_tokens = _first_int(
        usage,
        "output_tokens",
        "completion_tokens",
        "output_token_count",
        "completion_token_count",
    )
    total_tokens = _first_int(usage, "total_tokens", "total_token_count")
    token_usage = TokenUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=total_tokens,
    ).normalised()
    if (
        token_usage.input_tokens is None
        and token_usage.output_tokens is None
        and token_usage.total_tokens is None
    ):
        return None
    return token_usage


def _find_token_usage_payload(value) -> dict[str, Any] | None:
    if value is None:
        return None
    if isinstance(value, dict):
        for key in ("usage_metadata", "token_usage", "usage"):
            candidate = value.get(key)
            if isinstance(candidate, dict):
                return candidate
        response_metadata = value.get("response_metadata")
        if isinstance(response_metadata, dict):
            candidate = _find_token_usage_payload(response_metadata)
            if candidate is not None:
                return candidate
        messages = value.get("messages")
        if isinstance(messages, list):
            for message in reversed(messages):
                candidate = _find_token_usage_payload(message)
                if candidate is not None:
                    return candidate
        for candidate in value.values():
            if isinstance(candidate, dict):
                found = _find_token_usage_payload(candidate)
                if found is not None:
                    return found
        return None

    for attr in ("usage_metadata", "response_metadata"):
        candidate = getattr(value, attr, None)
        if isinstance(candidate, dict):
            found = _find_token_usage_payload(candidate)
            if found is not None:
                return found
    return None


def _first_int(payload: dict[str, Any], *keys: str) -> int | None:
    for key in keys:
        value = payload.get(key)
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
    return None


def normalise_model_identifier(model: str) -> str:
    if ":" in model:
        return model
    lowered = model.lower()
    if lowered.startswith("claude"):
        return f"anthropic:{model}"
    if lowered.startswith(("gpt-", "o1", "o3", "o4")):
        return f"openai:{model}"
    return model


def provider_env_var(model_id: str) -> str | None:
    provider = model_id.split(":", 1)[0].lower() if ":" in model_id else ""
    if provider == "openai":
        return "OPENAI_API_KEY"
    if provider == "anthropic":
        return "ANTHROPIC_API_KEY"
    return None


def _prepare_provider_api_key(model_id: str, api_key: str | None) -> tuple[str, str | None] | None:
    env_var = provider_env_var(model_id)
    if not api_key or not env_var:
        return None
    previous = os.environ.get(env_var)
    os.environ[env_var] = api_key
    return env_var, previous


def _restore_provider_api_key(state: tuple[str, str | None] | None) -> None:
    if state is None:
        return
    env_var, previous = state
    if previous is None:
        os.environ.pop(env_var, None)
    else:
        os.environ[env_var] = previous


def has_provider_api_key(model: str, settings: Settings | None = None) -> bool:
    model_id = normalise_model_identifier(model)
    if settings is not None and agent_api_key_from_env(model_id, settings.agent.api_key_env):
        return True
    env_var = provider_env_var(model_id)
    if env_var is None:
        return True
    return bool(os.environ.get(env_var))


def summarise_validation_error(exc: ValidationError, *, limit: int = 8) -> str:
    lines: list[str] = []
    for err in exc.errors()[:limit]:
        loc = ".".join(str(part) for part in err.get("loc", ()))
        msg = err.get("msg", "validation error")
        got = err.get("input", None)
        got_repr = repr(got) if not isinstance(got, (dict, list)) else f"<{type(got).__name__}>"
        lines.append(f"- {loc or '<root>'}: {msg} (got {got_repr})")
    extra = len(exc.errors()) - limit
    if extra > 0:
        lines.append(f"- ... and {extra} more")
    return "\n".join(lines) if lines else str(exc)
