from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import time
from dataclasses import dataclass, field
from pathlib import Path
from threading import BoundedSemaphore, Lock
from typing import Any

from obify.agents.base import AgentMedia, AgentRole
from obify.agents.providers.role_agent import ModelProviderError


DEFAULT_OPENAI_MAX_CONCURRENT_REQUESTS = 4
DEFAULT_OPENAI_MAX_OUTPUT_TOKENS = 16_384
DEFAULT_OPENAI_MAX_RETRIES = 1
DEFAULT_OPENAI_REQUEST_TIMEOUT_SEC = 600.0
DEFAULT_OPENAI_POLL_INTERVAL_SEC = 1.0


class OpenAIResponsesError(ModelProviderError):
    """Raised when the direct OpenAI Responses provider cannot run."""


@dataclass(frozen=True)
class OpenAIResponsesClient:
    """Direct OpenAI Responses API transport for Obify creative agents."""

    api_key: str | None
    base_url: str | None = None
    request_timeout_sec: float = DEFAULT_OPENAI_REQUEST_TIMEOUT_SEC
    max_output_tokens: int = DEFAULT_OPENAI_MAX_OUTPUT_TOKENS
    max_retries: int = DEFAULT_OPENAI_MAX_RETRIES
    max_concurrent_requests: int = DEFAULT_OPENAI_MAX_CONCURRENT_REQUESTS
    durable_requests: bool = False
    poll_interval_sec: float = DEFAULT_OPENAI_POLL_INTERVAL_SEC
    prompt_cache_enabled: bool = True
    prompt_cache_retention: str = "24h"
    role_max_output_tokens: dict[AgentRole, int] = field(
        default_factory=dict,
        repr=False,
        compare=False,
    )

    _client: Any = field(default=None, init=False, repr=False, compare=False)
    _request_slots: BoundedSemaphore = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "_request_slots",
            BoundedSemaphore(max(1, self.max_concurrent_requests)),
        )

    _client_lock: Lock = field(default_factory=Lock, init=False, repr=False, compare=False)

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
        cacheable_prompt: str | None = None,
        dynamic_prompt: str | None = None,
    ) -> dict[str, Any]:
        if not self.api_key:
            raise OpenAIResponsesError("missing OpenAI API key in settings.yaml")
        client = self._sdk_client()
        cacheable_prefix = cacheable_prompt.strip() if cacheable_prompt else None
        current_prompt = _combined_prompt(
            prompt,
            cacheable_prefix=cacheable_prefix,
            dynamic_prompt=dynamic_prompt,
        )
        cache_key = (
            _prompt_cache_key(role, instructions, cacheable_prefix)
            if self.prompt_cache_enabled and cacheable_prefix
            else None
        )
        max_output_tokens = self.role_max_output_tokens.get(role, self.max_output_tokens)
        total_api_latency_sec = 0.0
        total_queue_wait_sec = 0.0
        total_poll_count = 0
        total_poll_retry_count = 0
        background_retry_count = 0
        attempt_count = 2 if output_model is not None else 1

        for attempt in range(attempt_count):
            while True:
                request = _response_request(
                    role=role,
                    model=model,
                    prompt=current_prompt,
                    instructions=instructions,
                    temperature=temperature,
                    output_schema=output_schema,
                    media=media,
                    max_output_tokens=max_output_tokens,
                    background=self.durable_requests,
                    prompt_cache_key=cache_key,
                    prompt_cache_retention=self.prompt_cache_retention if cache_key else None,
                )
                queue_started = time.perf_counter()
                self._request_slots.acquire()
                total_queue_wait_sec += time.perf_counter() - queue_started
                started = time.perf_counter()
                try:
                    response = client.responses.create(**request)
                    if self.durable_requests:
                        response, poll_count, poll_retry_count = self._await_background_response(
                            client,
                            response,
                            role=role,
                        )
                        total_poll_count += poll_count
                        total_poll_retry_count += poll_retry_count
                except (
                    Exception
                ) as exc:  # pragma: no cover - integration behavior depends on SDK errors.
                    elapsed_sec = time.perf_counter() - started
                    error = (
                        exc
                        if isinstance(exc, OpenAIResponsesError)
                        else OpenAIResponsesError(f"OpenAI Responses API failed for {role}: {exc}")
                    )
                    existing_metadata = getattr(error, "metadata", None)
                    error.metadata = {
                        **_error_metadata(
                            exc,
                            total_api_latency_sec + elapsed_sec,
                            queue_wait_sec=total_queue_wait_sec,
                            structured_retry_count=attempt,
                        ),
                        **(existing_metadata if isinstance(existing_metadata, dict) else {}),
                        "provider_background_retry_count": background_retry_count,
                        **_prompt_cache_metadata(
                            enabled=bool(cache_key),
                            retention=self.prompt_cache_retention,
                        ),
                    }
                    if (
                        _should_retry_background_failure(error)
                        and background_retry_count < self.max_retries
                    ):
                        total_api_latency_sec += elapsed_sec
                        total_poll_count += _int_metadata(error.metadata, "provider_poll_count")
                        total_poll_retry_count += _int_metadata(
                            error.metadata,
                            "provider_poll_retry_count",
                        )
                        background_retry_count += 1
                        continue
                    if error is exc:
                        raise error
                    raise error from exc
                finally:
                    self._request_slots.release()
                break

            total_api_latency_sec += time.perf_counter() - started
            try:
                response_json = _response_json(response)
            except OpenAIResponsesError as error:
                error.metadata = {
                    **_response_metadata(response, total_api_latency_sec, total_queue_wait_sec),
                    "provider_error_type": error.__class__.__name__,
                    "provider_is_error": True,
                    "requested_max_output_tokens": max_output_tokens,
                    "structured_retry_count": attempt,
                    **_prompt_cache_metadata(
                        enabled=bool(cache_key),
                        retention=self.prompt_cache_retention,
                        usage=_mapping(getattr(response, "usage", None)),
                    ),
                }
                raise
            try:
                output = _validated_response(response_json, output_model)
            except Exception as exc:
                error = (
                    exc
                    if isinstance(exc, OpenAIResponsesError)
                    else OpenAIResponsesError(
                        f"OpenAI Responses API returned invalid structured output: {exc}"
                    )
                )
                error.metadata = {
                    **_response_metadata(response, total_api_latency_sec, total_queue_wait_sec),
                    "provider_error_type": error.__class__.__name__,
                    "provider_is_error": True,
                    "requested_max_output_tokens": max_output_tokens,
                    "structured_retry_count": attempt,
                    **_prompt_cache_metadata(
                        enabled=bool(cache_key),
                        retention=self.prompt_cache_retention,
                        usage=_mapping(getattr(response, "usage", None)),
                    ),
                }
                if attempt + 1 >= attempt_count:
                    if error is exc:
                        raise error
                    raise error from exc
                current_prompt = _structured_retry_prompt(current_prompt, error)
                continue

            existing_metadata = (
                output.get("metadata") if isinstance(output.get("metadata"), dict) else {}
            )
            output["metadata"] = {
                **existing_metadata,
                **_response_metadata(response, total_api_latency_sec, total_queue_wait_sec),
                "requested_max_output_tokens": max_output_tokens,
                "structured_retry_count": attempt,
                "provider_execution_mode": (
                    "background" if self.durable_requests else "synchronous"
                ),
                "provider_poll_count": total_poll_count,
                "provider_poll_retry_count": total_poll_retry_count,
                "provider_background_retry_count": background_retry_count,
                "provider_delivery_status": "confirmed",
                **_prompt_cache_metadata(
                    enabled=bool(cache_key),
                    retention=self.prompt_cache_retention,
                    usage=_mapping(getattr(response, "usage", None)),
                ),
            }
            return output

        raise AssertionError("unreachable OpenAI structured-output retry state")

    def _await_background_response(
        self,
        client: Any,
        response: object,
        *,
        role: AgentRole,
    ) -> tuple[object, int, int]:
        response_id = getattr(response, "id", None)
        if not isinstance(response_id, str) or not response_id:
            error = OpenAIResponsesError(
                f"OpenAI accepted the {role} background request without a response ID"
            )
            error.metadata = {
                "provider_delivery_status": "unknown",
                "provider_delivery_unknown": True,
                "provider_execution_mode": "background",
            }
            raise error

        poll_count = 0
        poll_retry_count = 0
        deadline = time.monotonic() + self.request_timeout_sec
        while getattr(response, "status", None) in {"queued", "in_progress"}:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                error = OpenAIResponsesError(
                    f"OpenAI background response {response_id} did not finish before timeout"
                )
                error.metadata = {
                    "provider_response_id": response_id,
                    "provider_delivery_status": "accepted",
                    "provider_delivery_unknown": False,
                    "provider_execution_mode": "background",
                    "provider_poll_count": poll_count,
                    "provider_poll_retry_count": poll_retry_count,
                }
                raise error
            if self.poll_interval_sec > 0:
                time.sleep(min(self.poll_interval_sec, remaining))
            try:
                response = client.responses.retrieve(response_id)
            except Exception as exc:
                if poll_retry_count < self.max_retries:
                    poll_retry_count += 1
                    continue
                error = OpenAIResponsesError(
                    f"OpenAI background response {response_id} could not be retrieved: {exc}"
                )
                error.metadata = {
                    "provider_response_id": response_id,
                    "provider_delivery_status": "accepted",
                    "provider_delivery_unknown": False,
                    "provider_execution_mode": "background",
                    "provider_poll_count": poll_count,
                    "provider_poll_retry_count": poll_retry_count,
                }
                raise error from exc
            poll_count += 1

        status = getattr(response, "status", None)
        if status != "completed":
            response_error = _mapping(getattr(response, "error", None))
            error = OpenAIResponsesError(
                f"OpenAI background response {response_id} ended with status {status or 'unknown'}"
                f"{_response_error_suffix(response_error)}"
            )
            error.metadata = {
                **_response_metadata(response, 0.0),
                "provider_delivery_status": "accepted",
                "provider_delivery_unknown": False,
                "provider_execution_mode": "background",
                "provider_poll_count": poll_count,
                "provider_poll_retry_count": poll_retry_count,
                "provider_terminal_retryable": _retryable_response_failure(response),
                "provider_error_code": response_error.get("code"),
                "provider_error_type": response_error.get("type"),
                "provider_error_message": response_error.get("message"),
            }
            raise error
        return response, poll_count, poll_retry_count

    def _sdk_client(self) -> Any:
        client = self._client
        if client is not None:
            return client
        with self._client_lock:
            client = self._client
            if client is not None:
                return client
            try:
                from openai import OpenAI
            except ImportError as exc:
                raise OpenAIResponsesError(
                    "OpenAI Python SDK is not installed. Install Obify with the 'models' extra."
                ) from exc
            client_kwargs: dict[str, Any] = {
                "api_key": self.api_key,
                "timeout": self.request_timeout_sec,
                "max_retries": 0 if self.durable_requests else self.max_retries,
            }
            if self.base_url:
                client_kwargs["base_url"] = self.base_url
            client = OpenAI(**client_kwargs)
            object.__setattr__(self, "_client", client)
            return client


def _response_request(
    *,
    role: AgentRole,
    model: str,
    prompt: str,
    instructions: str,
    temperature: float,
    output_schema: dict[str, Any] | None,
    media: tuple[AgentMedia, ...],
    max_output_tokens: int,
    background: bool = False,
    prompt_cache_key: str | None = None,
    prompt_cache_retention: str | None = None,
) -> dict[str, Any]:
    request: dict[str, Any] = {
        "model": model,
        "instructions": instructions,
        "input": _response_input(prompt, media=media),
        "max_output_tokens": max_output_tokens,
        "store": False,
    }
    if background:
        request["background"] = True
    if prompt_cache_key:
        request["prompt_cache_key"] = prompt_cache_key
    if prompt_cache_retention:
        request["prompt_cache_retention"] = prompt_cache_retention
    if _supports_temperature(model):
        request["temperature"] = temperature
    if output_schema is not None:
        request["text"] = {
            "format": {
                "type": "json_schema",
                "name": f"obify_{role}",
                "schema": output_schema,
                "strict": False,
            }
        }
    return request


def _supports_temperature(model: str) -> bool:
    normalized = model.strip().lower()
    return not normalized.startswith(("gpt-5", "o1", "o3", "o4"))


def _response_input(prompt: str, *, media: tuple[AgentMedia, ...]) -> str | list[dict[str, Any]]:
    if not media:
        return prompt
    content: list[dict[str, Any]] = [{"type": "input_text", "text": prompt}]
    for item in media:
        if item.kind != "image":
            raise OpenAIResponsesError(f"unsupported OpenAI media kind: {item.kind}")
        label = f"Attached image: {item.label}" if item.label else "Attached image"
        content.append({"type": "input_text", "text": label})
        content.append({"type": "input_image", "image_url": _image_data_url(item)})
    return [{"role": "user", "content": content}]


def _image_data_url(media: AgentMedia) -> str:
    path = Path(media.path)
    if not path.exists() or not path.is_file():
        raise OpenAIResponsesError(f"OpenAI image media does not exist: {media.path}")
    mime_type = media.mime_type or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    if not mime_type.startswith("image/"):
        raise OpenAIResponsesError(f"OpenAI media must be an image: {media.path}")
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def _response_json(response: object) -> dict[str, Any]:
    parsed = getattr(response, "output_parsed", None)
    if parsed is not None:
        mapping = _mapping(parsed)
        if mapping:
            return mapping
    text = getattr(response, "output_text", None)
    if not isinstance(text, str) or not text.strip():
        refusal = _response_refusal(response)
        detail = f": {refusal}" if refusal else ""
        raise OpenAIResponsesError(f"OpenAI Responses API returned no text content{detail}")
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise OpenAIResponsesError(
            "OpenAI Responses API did not return valid structured JSON"
        ) from exc
    if not isinstance(value, dict):
        raise OpenAIResponsesError("OpenAI Responses API returned a non-object structured response")
    return value


def _validated_response(output: dict[str, Any], output_model: type[Any] | None) -> dict[str, Any]:
    if output_model is None:
        return output
    validated = output_model.model_validate(output)
    dumped = validated.model_dump(mode="json")
    if not isinstance(dumped, dict):
        raise OpenAIResponsesError("OpenAI Responses API returned a non-object validated response")
    return dumped


def _structured_retry_prompt(prompt: str, error: Exception) -> str:
    return (
        f"{prompt}\n\n"
        "The previous response failed the supplied structured-output contract. "
        "Return a corrected JSON response that satisfies the exact schema and enum values. "
        f"Validation error: {error}"
    )


def _combined_prompt(
    prompt: str,
    *,
    cacheable_prefix: str | None,
    dynamic_prompt: str | None,
) -> str:
    if not cacheable_prefix:
        return prompt
    return f"{cacheable_prefix}\n\n{dynamic_prompt or prompt}"


def _prompt_cache_key(role: AgentRole, instructions: str, cacheable_prefix: str) -> str:
    digest = hashlib.sha256(f"{instructions}\n{cacheable_prefix}".encode("utf-8")).hexdigest()
    return f"obify:{role}:{digest[:32]}"


def _prompt_cache_metadata(
    *,
    enabled: bool,
    retention: str,
    usage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    usage = usage or {}
    details = usage.get("input_tokens_details")
    cached_tokens = details.get("cached_tokens") if isinstance(details, dict) else 0
    input_tokens = int(usage.get("input_tokens") or 0)
    cache_read_tokens = int(cached_tokens or 0)
    return {
        "provider_prompt_cache_enabled": enabled,
        "provider_prompt_cache_ttl": retention if enabled else None,
        "provider_cache_creation_input_tokens": 0,
        "provider_cache_read_input_tokens": cache_read_tokens,
        "provider_uncached_input_tokens": max(0, input_tokens - cache_read_tokens),
    }


def _response_refusal(response: object) -> str | None:
    for item in getattr(response, "output", ()) or ():
        for content in getattr(item, "content", ()) or ():
            refusal = getattr(content, "refusal", None)
            if isinstance(refusal, str) and refusal.strip():
                return refusal.strip()
    return None


def _response_metadata(
    response: object, elapsed_sec: float, queue_wait_sec: float = 0.0
) -> dict[str, Any]:
    return _without_none(
        {
            "provider_api_latency_sec": round(elapsed_sec, 3),
            "provider_queue_wait_sec": round(queue_wait_sec, 3),
            "provider_request_id": getattr(response, "_request_id", None),
            "provider_response_id": getattr(response, "id", None),
            "provider_response_model": getattr(response, "model", None),
            "provider_response_status": getattr(response, "status", None),
            "provider_incomplete_details": _mapping(getattr(response, "incomplete_details", None))
            or None,
            "provider_error": _mapping(getattr(response, "error", None)) or None,
            "provider_service_tier": getattr(response, "service_tier", None),
            "provider_is_error": False,
            "usage": _mapping(getattr(response, "usage", None)) or None,
        }
    )


def _error_metadata(
    error: Exception,
    elapsed_sec: float,
    *,
    queue_wait_sec: float = 0.0,
    structured_retry_count: int,
) -> dict[str, Any]:
    status_code = getattr(error, "status_code", None)
    delivery_unknown = status_code is None or status_code >= 500
    return _without_none(
        {
            "provider_api_latency_sec": round(elapsed_sec, 3),
            "provider_queue_wait_sec": round(queue_wait_sec, 3),
            "provider_error_type": error.__class__.__name__,
            "provider_status_code": status_code,
            "provider_request_id": getattr(error, "request_id", None),
            "provider_rate_limited": status_code == 429,
            "provider_retry_after_sec": _retry_after_sec(error),
            "provider_is_error": True,
            "provider_delivery_status": "unknown" if delivery_unknown else "rejected",
            "provider_delivery_unknown": delivery_unknown,
            "structured_retry_count": structured_retry_count,
        }
    )


def _retry_after_sec(error: Exception) -> float | None:
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None) or getattr(error, "headers", None)
    if headers is None:
        return None
    retry_after_ms = headers.get("retry-after-ms")
    retry_after = headers.get("retry-after")
    try:
        if retry_after_ms is not None:
            return max(0.0, float(retry_after_ms) / 1000.0)
        if retry_after is not None:
            return max(0.0, float(retry_after))
    except (TypeError, ValueError):
        return None
    return None


def _should_retry_background_failure(error: Exception) -> bool:
    metadata = getattr(error, "metadata", None)
    if not isinstance(metadata, dict):
        return False
    return (
        metadata.get("provider_execution_mode") == "background"
        and metadata.get("provider_delivery_status") == "accepted"
        and metadata.get("provider_response_status") == "failed"
        and metadata.get("provider_terminal_retryable") is True
    )


def _retryable_response_failure(response: object) -> bool:
    if getattr(response, "status", None) != "failed":
        return False
    response_error = _mapping(getattr(response, "error", None))
    if not response_error:
        return True
    markers = {
        str(response_error.get(key) or "").strip().lower()
        for key in ("code", "type")
        if str(response_error.get(key) or "").strip()
    }
    permanent_markers = {
        "invalid_request_error",
        "authentication_error",
        "permission_error",
        "not_found_error",
        "content_filter",
        "policy_violation",
        "unsupported_value",
        "context_length_exceeded",
    }
    if markers & permanent_markers:
        return False
    retryable_markers = {
        "server_error",
        "internal_error",
        "rate_limit_error",
        "temporarily_unavailable",
        "timeout",
        "overloaded_error",
    }
    return bool(markers & retryable_markers) or not markers


def _response_error_suffix(error: dict[str, Any]) -> str:
    if not error:
        return ""
    code_or_type = str(error.get("code") or error.get("type") or "").strip()
    message = str(error.get("message") or "").strip()
    if code_or_type and message:
        return f": {code_or_type}: {message}"
    if message:
        return f": {message}"
    if code_or_type:
        return f": {code_or_type}"
    return ""


def _int_metadata(metadata: dict[str, Any], key: str) -> int:
    value = metadata.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _mapping(value: object) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    if hasattr(value, "model_dump"):
        dumped = value.model_dump(mode="json")  # type: ignore[attr-defined]
        return dict(dumped) if isinstance(dumped, dict) else {}
    return {
        key: getattr(value, key, None)
        for key in ("code", "type", "message")
        if getattr(value, key, None) is not None
    }


def _without_none(values: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value is not None}
