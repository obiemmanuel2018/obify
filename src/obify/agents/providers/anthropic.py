from __future__ import annotations

import base64
import json
import mimetypes
import time
from dataclasses import dataclass, field
from pathlib import Path
from threading import BoundedSemaphore, Lock
from typing import Any
from uuid import uuid4

from obify.agents.base import AgentMedia, AgentRole
from obify.agents.providers.role_agent import ModelProviderError


DEFAULT_ANTHROPIC_MAX_CONCURRENT_REQUESTS = 4
DEFAULT_ANTHROPIC_MAX_OUTPUT_TOKENS = 16_384
DEFAULT_ANTHROPIC_MAX_RETRIES = 1
DEFAULT_ANTHROPIC_REQUEST_TIMEOUT_SEC = 600.0
DEFAULT_ANTHROPIC_POLL_INTERVAL_SEC = 1.0
SUPPORTED_IMAGE_MIME_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}


class AnthropicMessagesError(ModelProviderError):
    """Raised when the direct Anthropic Messages provider cannot run."""


@dataclass(frozen=True)
class AnthropicMessagesClient:
    """Direct Anthropic Messages API transport for Obify creative agents."""

    api_key: str | None
    base_url: str | None = None
    request_timeout_sec: float = DEFAULT_ANTHROPIC_REQUEST_TIMEOUT_SEC
    max_output_tokens: int = DEFAULT_ANTHROPIC_MAX_OUTPUT_TOKENS
    max_retries: int = DEFAULT_ANTHROPIC_MAX_RETRIES
    max_concurrent_requests: int = DEFAULT_ANTHROPIC_MAX_CONCURRENT_REQUESTS
    durable_requests: bool = False
    poll_interval_sec: float = DEFAULT_ANTHROPIC_POLL_INTERVAL_SEC

    cache_system_prompt: bool = True
    role_max_output_tokens: dict[AgentRole, int] = field(
        default_factory=dict,
        repr=False,
        compare=False,
    )

    _client: Any = field(default=None, init=False, repr=False, compare=False)
    _client_lock: Lock = field(default_factory=Lock, init=False, repr=False, compare=False)
    _request_slots: BoundedSemaphore = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "_request_slots",
            BoundedSemaphore(max(1, self.max_concurrent_requests)),
        )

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
            raise AnthropicMessagesError("missing Anthropic API key in settings.yaml")
        max_output_tokens = self.role_max_output_tokens.get(role, self.max_output_tokens)
        request: dict[str, Any] = {
            "model": model,
            "max_tokens": max_output_tokens,
            "system": _system_prompt(
                instructions,
                cache_system_prompt=self.cache_system_prompt,
            ),
            "messages": [{"role": "user", "content": _message_content(prompt, media)}],
            "temperature": temperature,
        }
        schema = output_model.model_json_schema() if output_model is not None else output_schema
        if schema is not None:
            request["output_config"] = {
                "format": {
                    "type": "json_schema",
                    "schema": _anthropic_schema(schema, role=role),
                }
            }

        queue_started = time.perf_counter()
        self._request_slots.acquire()
        queue_wait_sec = time.perf_counter() - queue_started
        started = time.perf_counter()
        durable_metadata: dict[str, Any] = {}
        batch_retry_count = 0
        try:
            client = self._sdk_client()
            while True:
                try:
                    if self.durable_requests:
                        response, durable_metadata = self._run_durable_batch(
                            client,
                            request,
                            role=role,
                        )
                    else:
                        response = client.messages.create(**request)
                except (
                    Exception
                ) as exc:  # pragma: no cover - integration behavior depends on SDK errors.
                    error = (
                        exc
                        if isinstance(exc, AnthropicMessagesError)
                        else AnthropicMessagesError(
                            f"Anthropic Messages API failed for {role}: {exc}"
                        )
                    )
                    existing_metadata = getattr(error, "metadata", None)
                    error.metadata = {
                        **_error_metadata(
                            exc,
                            time.perf_counter() - started,
                            queue_wait_sec=queue_wait_sec,
                        ),
                        **(existing_metadata if isinstance(existing_metadata, dict) else {}),
                        "provider_batch_retry_count": batch_retry_count,
                    }
                    if _should_retry_batch_failure(error) and batch_retry_count < self.max_retries:
                        batch_retry_count += 1
                        continue
                    if error is exc:
                        raise error
                    raise error from exc
                break
        finally:
            self._request_slots.release()
        elapsed_sec = time.perf_counter() - started
        try:
            if getattr(response, "stop_reason", None) == "max_tokens":
                raise AnthropicMessagesError(
                    f"Anthropic truncated the {role} response at its {max_output_tokens}-token "
                    f"output limit. Increase the {role} max_output_tokens setting and retry."
                )
            output = _response_json(response)
            output = _validated_response(output, output_model)
        except Exception as exc:
            error = (
                exc
                if isinstance(exc, AnthropicMessagesError)
                else AnthropicMessagesError(
                    f"Anthropic Messages API returned invalid structured output: {exc}"
                )
            )
            error.metadata = {
                **_response_metadata(response, elapsed_sec, queue_wait_sec),
                **durable_metadata,
                "requested_max_output_tokens": max_output_tokens,
                "provider_error_type": error.__class__.__name__,
                "provider_is_error": True,
            }
            if error is exc:
                raise error
            raise error from exc
        existing_metadata = (
            output.get("metadata") if isinstance(output.get("metadata"), dict) else {}
        )
        output["metadata"] = {
            **existing_metadata,
            **_response_metadata(response, elapsed_sec, queue_wait_sec),
            **durable_metadata,
            "requested_max_output_tokens": max_output_tokens,
            "provider_execution_mode": "batch" if self.durable_requests else "synchronous",
            "provider_batch_retry_count": batch_retry_count,
            "provider_delivery_status": "confirmed",
        }
        return output

    def _run_durable_batch(
        self,
        client: Any,
        request: dict[str, Any],
        *,
        role: AgentRole,
    ) -> tuple[object, dict[str, Any]]:
        custom_id = f"obify-{role}-{uuid4().hex}"
        batch = client.messages.batches.create(
            requests=[{"custom_id": custom_id, "params": request}]
        )
        batch_id = getattr(batch, "id", None)
        if not isinstance(batch_id, str) or not batch_id:
            error = AnthropicMessagesError(
                f"Anthropic accepted the {role} batch without a batch ID"
            )
            error.metadata = {
                "provider_delivery_status": "unknown",
                "provider_delivery_unknown": True,
                "provider_execution_mode": "batch",
                "provider_batch_custom_id": custom_id,
            }
            raise error

        create_request_id = getattr(batch, "_request_id", None)
        poll_count = 0
        poll_retry_count = 0
        deadline = time.monotonic() + self.request_timeout_sec

        def batch_metadata(**extra: Any) -> dict[str, Any]:
            return _without_none(
                {
                    "provider_batch_id": batch_id,
                    "provider_batch_custom_id": custom_id,
                    "provider_batch_request_id": create_request_id,
                    "provider_execution_mode": "batch",
                    "provider_delivery_status": "accepted",
                    "provider_delivery_unknown": False,
                    "provider_poll_count": poll_count,
                    "provider_poll_retry_count": poll_retry_count,
                    **extra,
                }
            )

        def read(operation: Any, description: str) -> Any:
            nonlocal poll_retry_count
            while True:
                try:
                    return operation()
                except Exception as exc:
                    if poll_retry_count >= self.max_retries:
                        error = AnthropicMessagesError(
                            f"Anthropic batch {batch_id} {description} failed: {exc}"
                        )
                        error.metadata = batch_metadata()
                        raise error from exc
                    poll_retry_count += 1
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        error = AnthropicMessagesError(
                            f"Anthropic batch {batch_id} did not finish before timeout"
                        )
                        error.metadata = batch_metadata()
                        raise error from exc
                    if self.poll_interval_sec > 0:
                        time.sleep(min(self.poll_interval_sec, remaining))

        while getattr(batch, "processing_status", None) != "ended":
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                error = AnthropicMessagesError(
                    f"Anthropic batch {batch_id} did not finish before timeout"
                )
                error.metadata = batch_metadata()
                raise error
            if self.poll_interval_sec > 0:
                time.sleep(min(self.poll_interval_sec, remaining))
            batch = read(
                lambda: client.messages.batches.retrieve(batch_id),
                "status retrieval",
            )
            poll_count += 1

        result_items = read(
            lambda: client.messages.batches.results(batch_id),
            "result retrieval",
        )
        item = next(
            (item for item in result_items if getattr(item, "custom_id", None) == custom_id),
            None,
        )
        if item is None:
            error = AnthropicMessagesError(
                f"Anthropic batch {batch_id} returned no result for {custom_id}"
            )
            error.metadata = batch_metadata()
            raise error
        result = getattr(item, "result", None)
        result_type = getattr(result, "type", None)
        if result_type != "succeeded":
            result_error = _mapping(getattr(result, "error", None))
            error = AnthropicMessagesError(
                f"Anthropic batch {batch_id} ended with result {result_type or 'unknown'}"
                f"{_batch_error_suffix(result_error)}"
            )
            error.metadata = batch_metadata(
                provider_batch_result_type=result_type,
                provider_batch_error=result_error or None,
                provider_batch_error_type=result_error.get("type"),
                provider_batch_error_message=result_error.get("message"),
                provider_batch_terminal_retryable=_retryable_batch_result_error(result_error),
            )
            raise error
        message = getattr(result, "message", None)
        if message is None:
            error = AnthropicMessagesError(
                f"Anthropic batch {batch_id} succeeded without a message"
            )
            error.metadata = batch_metadata(provider_batch_result_type=result_type)
            raise error
        return message, batch_metadata(provider_batch_result_type=result_type)

    def _sdk_client(self) -> Any:
        client = self._client
        if client is not None:
            return client
        with self._client_lock:
            client = self._client
            if client is not None:
                return client
            try:
                from anthropic import Anthropic
            except ImportError as exc:
                raise AnthropicMessagesError(
                    "Anthropic Python SDK is not installed. Install Obify with the 'models' extra."
                ) from exc
            client_kwargs: dict[str, Any] = {
                "api_key": self.api_key,
                "timeout": self.request_timeout_sec,
                "max_retries": 0 if self.durable_requests else self.max_retries,
            }
            if self.base_url:
                client_kwargs["base_url"] = self.base_url
            client = Anthropic(**client_kwargs)
            object.__setattr__(self, "_client", client)
            return client


def _anthropic_schema(schema: dict[str, Any], *, role: AgentRole | None = None) -> dict[str, Any]:
    if role == "visual_director" and _is_visual_director_scene_schema(schema):
        return _visual_director_scene_anthropic_schema()
    if role == "scene_writer" and _is_scene_writer_schema(schema):
        return _scene_writer_anthropic_schema()
    if role == "publisher" and _is_publisher_schema(schema):
        return _publisher_anthropic_schema()
    try:
        from anthropic import transform_schema
    except ImportError:
        transformed = schema
    else:
        transformed = transform_schema(schema)
    if not isinstance(transformed, dict):
        raise AnthropicMessagesError("Anthropic schema transformation returned a non-object schema")
    return _compact_anthropic_schema(transformed)


def _is_scene_writer_schema(schema: dict[str, Any]) -> bool:
    defs = schema.get("$defs")
    return isinstance(defs, dict) and "SceneWriterIntentOutput" in defs


def _is_publisher_schema(schema: dict[str, Any]) -> bool:
    defs = schema.get("$defs")
    return isinstance(defs, dict) and "PublisherIntentOutput" in defs


def _is_visual_director_scene_schema(schema: dict[str, Any]) -> bool:
    defs = schema.get("$defs")
    return isinstance(defs, dict) and "VisualDirectorSceneIntentOutput" in defs


def _visual_director_scene_anthropic_schema() -> dict[str, Any]:
    """Flatten the scene contract to avoid Anthropic's schema-complexity rejection."""

    string = {"type": "string"}
    string_array = {"type": "array", "items": string}
    cast_member = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "entity_id": string,
            "entity_type": {
                "type": "string",
                "enum": [
                    "named_identity",
                    "recurring_role",
                    "anonymous_ensemble",
                    "generic_extra",
                ],
            },
            "prominence": {
                "type": "string",
                "enum": ["primary", "secondary", "background"],
            },
            "face_visibility": {
                "type": "string",
                "enum": ["clear", "partial", "hidden", "none", "unknown"],
            },
            "continuity_mode": {
                "type": "string",
                "enum": ["required", "preferred", "off"],
            },
            "look_id": string,
            "moment_id": string,
            "state_tags": string_array,
            "held_props": string_array,
        },
        "required": [
            "entity_id",
            "entity_type",
            "prominence",
            "face_visibility",
            "continuity_mode",
            "look_id",
            "moment_id",
            "state_tags",
            "held_props",
        ],
    }
    clip_direction = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "clip_id": string,
            "prompt": string,
            "visible_character_ids": string_array,
            "cast": {"type": "array", "items": cast_member},
            "asset_action": {
                "type": "string",
                "enum": ["reuse_existing", "import", "generate"],
            },
            "source_path": string,
        },
        "required": [
            "clip_id",
            "prompt",
            "visible_character_ids",
            "cast",
            "asset_action",
            "source_path",
        ],
    }
    intent = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "clip_directions": {
                "type": "array",
                "items": clip_direction,
                "minItems": 1,
            }
        },
        "required": ["clip_directions"],
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {"intent": intent},
        "required": ["intent"],
    }


def _scene_writer_anthropic_schema() -> dict[str, Any]:
    string_array = {"type": "array", "items": {"type": "string"}}

    segment = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "text": {"type": "string"},
            "visual_anchor": {"type": "string"},
            "character_ids": string_array,
            "source_notes": string_array,
            "source_ids": string_array,
            "claim_ids": string_array,
        },
        "required": ["text", "visual_anchor"],
    }
    intent = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "segments": {"type": "array", "items": segment, "minItems": 1},
        },
        "required": ["segments"],
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {"intent": intent},
        "required": ["intent"],
    }


def _publisher_anthropic_schema() -> dict[str, Any]:
    string = {"type": "string"}
    string_array = {"type": "array", "items": string}
    art_direction = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "visual_strategy": {
                "type": "string",
                "enum": [
                    "reaction_evidence",
                    "contradiction",
                    "mechanism",
                    "object",
                    "transformation",
                    "unanswered_evidence",
                ],
            },
            "primary_subject": string,
            "emotional_read": string,
            "supporting_proof": string,
            "composition": string,
            "text_safe_zone": {
                "type": "string",
                "enum": ["left", "right", "top", "bottom", "none"],
            },
            "graphic_device": {
                "type": "string",
                "enum": [
                    "auto",
                    "none",
                    "arrow",
                    "circle",
                    "underline",
                    "highlight",
                    "divider",
                ],
            },
            "evidence_anchor": string,
        },
        "required": [
            "visual_strategy",
            "primary_subject",
            "emotional_read",
            "composition",
            "text_safe_zone",
            "graphic_device",
            "evidence_anchor",
        ],
    }
    thumbnail_concept = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "overlay_text": string,
            "visual_direction": string,
            "source_hint": string,
            "rationale": string,
            "art_direction": art_direction,
        },
        "required": ["overlay_text", "visual_direction", "rationale", "art_direction"],
    }
    packaging_candidate = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "candidate_id": string,
            "title": string,
            "overlay_text": string,
            "visual_direction": string,
            "source_hint": string,
            "title_message": string,
            "thumbnail_message": string,
            "click_question": string,
            "personal_stakes": string,
            "art_direction": art_direction,
            "viewer_promise": string,
            "click_trigger": string,
            "claim_support": string,
            "title_thumbnail_relationship": string,
            "angle": {
                "type": "string",
                "enum": [
                    "human_pressure",
                    "contradiction",
                    "hidden_mechanism",
                    "dangerous_object",
                    "transformation",
                    "unanswered_evidence",
                ],
            },
        },
        "required": [
            "candidate_id",
            "title",
            "overlay_text",
            "visual_direction",
            "title_message",
            "thumbnail_message",
            "click_question",
            "personal_stakes",
            "art_direction",
            "viewer_promise",
            "click_trigger",
            "claim_support",
            "title_thumbnail_relationship",
            "angle",
        ],
    }
    intent = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "title": string,
            "description": string,
            "thumbnail_concepts": {
                "type": "array",
                "items": thumbnail_concept,
                "minItems": 1,
            },
            "packaging_candidates": {
                "type": "array",
                "items": packaging_candidate,
            },
            "alternate_titles": string_array,
            "hashtags": string_array,
            "tags": string_array,
            "pinned_comment": string,
            "viewer_promise": string,
            "psychology_angle": {
                "type": "string",
                "enum": [
                    "identity_tension",
                    "contradiction",
                    "hidden_mechanism",
                    "relief_promise",
                    "mistake_correction",
                    "unfinished_question",
                ],
            },
            "click_trigger": string,
            "title_thumbnail_pairing": string,
            "ctr_risk": {"type": "string", "enum": ["low", "medium", "high"]},
            "ctr_risk_reason": string,
        },
        "required": [
            "title",
            "description",
            "thumbnail_concepts",
            "packaging_candidates",
            "alternate_titles",
            "hashtags",
            "tags",
            "viewer_promise",
            "psychology_angle",
            "click_trigger",
            "title_thumbnail_pairing",
            "ctr_risk",
            "ctr_risk_reason",
        ],
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {"intent": intent},
        "required": ["intent"],
    }


def _compact_anthropic_schema(value: object, *, property_map: bool = False) -> object:
    if isinstance(value, list):
        return [_compact_anthropic_schema(item) for item in value]
    if not isinstance(value, dict):
        return value
    nullable = _nullable_union_branch(value) if not property_map else None
    if nullable is not None:
        return _compact_anthropic_schema(nullable)
    compacted: dict[str, Any] = {}
    for key, item in value.items():
        if not property_map and key in {"title", "description", "default", "examples"}:
            continue
        compacted[key] = _compact_anthropic_schema(item, property_map=key == "properties")
    return compacted


def _nullable_union_branch(value: dict[str, Any]) -> dict[str, Any] | None:
    for union_key in ("anyOf", "oneOf"):
        branches = value.get(union_key)
        if not isinstance(branches, list) or len(branches) != 2:
            continue
        non_null = [
            branch
            for branch in branches
            if not (isinstance(branch, dict) and branch.get("type") == "null")
        ]
        if len(non_null) == 1 and isinstance(non_null[0], dict):
            merged = {
                key: item
                for key, item in value.items()
                if key not in {union_key, "title", "description", "default", "examples"}
            }
            merged.update(non_null[0])
            return merged
    return None


def _validated_response(output: dict[str, Any], output_model: type[Any] | None) -> dict[str, Any]:
    if output_model is None:
        return output
    validated = output_model.model_validate(output)
    dumped = validated.model_dump(mode="json")
    if not isinstance(dumped, dict):
        raise AnthropicMessagesError(
            "Anthropic Messages API returned a non-object validated response"
        )
    return dumped


def _system_prompt(
    instructions: str,
    *,
    cache_system_prompt: bool,
) -> str | list[dict[str, Any]]:
    if not cache_system_prompt:
        return instructions
    return [
        {
            "type": "text",
            "text": instructions,
            "cache_control": {"type": "ephemeral"},
        }
    ]


def _message_content(prompt: str, media: tuple[AgentMedia, ...]) -> str | list[dict[str, Any]]:
    if not media:
        return prompt
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for item in media:
        if item.kind != "image":
            raise AnthropicMessagesError(f"unsupported Anthropic media kind: {item.kind}")
        path = Path(item.path)
        if not path.exists() or not path.is_file():
            raise AnthropicMessagesError(f"Anthropic agent image media does not exist: {item.path}")
        mime_type = item.mime_type or mimetypes.guess_type(path.name)[0]
        if mime_type not in SUPPORTED_IMAGE_MIME_TYPES:
            raise AnthropicMessagesError(
                f"unsupported Anthropic image media type: {mime_type or 'unknown'}"
            )
        content.append(
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": mime_type,
                    "data": base64.b64encode(path.read_bytes()).decode("ascii"),
                },
            }
        )
    return content


def _response_json(response: object) -> dict[str, Any]:
    text = "".join(_text_from_block(block) for block in getattr(response, "content", ()))
    if not text.strip():
        raise AnthropicMessagesError("Anthropic Messages API returned no text content")
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AnthropicMessagesError(
            "Anthropic Messages API did not return valid structured JSON"
        ) from exc
    if not isinstance(value, dict):
        raise AnthropicMessagesError(
            "Anthropic Messages API returned a non-object structured response"
        )
    return value


def _text_from_block(block: object) -> str:
    if isinstance(block, dict):
        return str(block.get("text") or "") if block.get("type") == "text" else ""
    return str(getattr(block, "text", "") or "") if getattr(block, "type", None) == "text" else ""


def _response_metadata(
    response: object, elapsed_sec: float, queue_wait_sec: float = 0.0
) -> dict[str, Any]:
    usage = _mapping(getattr(response, "usage", None))
    return _without_none(
        {
            "provider_api_latency_sec": round(elapsed_sec, 3),
            "provider_queue_wait_sec": round(queue_wait_sec, 3),
            "provider_request_id": getattr(response, "_request_id", None),
            "provider_message_id": getattr(response, "id", None),
            "provider_response_model": getattr(response, "model", None),
            "provider_stop_reason": getattr(response, "stop_reason", None),
            "provider_stop_sequence": getattr(response, "stop_sequence", None),
            "provider_is_error": False,
            "usage": usage or None,
        }
    )


def _error_metadata(
    error: Exception,
    elapsed_sec: float,
    *,
    queue_wait_sec: float = 0.0,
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


def _should_retry_batch_failure(error: Exception) -> bool:
    metadata = getattr(error, "metadata", None)
    if not isinstance(metadata, dict):
        return False
    return (
        metadata.get("provider_execution_mode") == "batch"
        and metadata.get("provider_delivery_status") == "accepted"
        and metadata.get("provider_batch_result_type") == "errored"
        and metadata.get("provider_batch_terminal_retryable") is True
    )


def _retryable_batch_result_error(error: dict[str, Any]) -> bool:
    if not error:
        return True
    error_type = str(error.get("type") or "").strip().lower()
    if not error_type:
        return True
    permanent_types = {
        "invalid_request_error",
        "authentication_error",
        "permission_error",
        "not_found_error",
        "content_filter_error",
        "policy_error",
        "billing_error",
    }
    if error_type in permanent_types:
        return False
    retryable_types = {
        "api_error",
        "overloaded_error",
        "rate_limit_error",
        "timeout_error",
        "server_error",
        "internal_error",
        "temporarily_unavailable",
    }
    return error_type in retryable_types


def _mapping(value: object) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    if hasattr(value, "model_dump"):
        dumped = value.model_dump(mode="json")  # type: ignore[attr-defined]
        return dict(dumped) if isinstance(dumped, dict) else {}
    mapped = {
        key: getattr(value, key, None)
        for key in ("type", "message")
        if getattr(value, key, None) is not None
    }
    return mapped


def _batch_error_suffix(error: dict[str, Any]) -> str:
    if not error:
        return ""
    error_type = str(error.get("type") or "").strip()
    message = str(error.get("message") or "").strip()
    if error_type and message:
        return f": {error_type}: {message}"
    if message:
        return f": {message}"
    if error_type:
        return f": {error_type}"
    return ""


def _without_none(values: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in values.items() if value is not None}
