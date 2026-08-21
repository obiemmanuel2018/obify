from __future__ import annotations

import base64
import time
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import ModuleType, SimpleNamespace
from threading import Lock

import pytest
from pydantic import BaseModel, Field

from obify.agents import AgentMedia
from obify.agents.providers.anthropic import (
    AnthropicMessagesClient,
    AnthropicMessagesError,
    _anthropic_schema,
)
from obify.agents.structured_outputs import (
    PublisherAgentOutput,
    VisualDirectorAgentOutput,
)


class _FakeUsage:
    def model_dump(self, *, mode: str) -> dict[str, int]:
        assert mode == "json"
        return {
            "input_tokens": 240,
            "output_tokens": 60,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
        }


def _install_fake_anthropic(
    monkeypatch: pytest.MonkeyPatch,
    *,
    captured: dict[str, object],
    response: object | None = None,
    error: Exception | None = None,
) -> None:
    class FakeMessages:
        def _respond(self, method: str, kwargs: dict[str, object]) -> object:
            captured["method"] = method
            captured["request"] = kwargs
            requests = captured.setdefault("requests", [])
            assert isinstance(requests, list)
            requests.append(kwargs)
            if error is not None:
                raise error
            assert response is not None
            return response

        def create(self, **kwargs: object) -> object:
            return self._respond("create", kwargs)

        def parse(self, **kwargs: object) -> object:
            return self._respond("parse", kwargs)

    class FakeAnthropic:
        def __init__(self, **kwargs: object) -> None:
            captured["client_count"] = int(captured.get("client_count", 0)) + 1
            captured["client"] = kwargs
            self.messages = FakeMessages()

    sdk = ModuleType("anthropic")
    sdk.Anthropic = FakeAnthropic
    monkeypatch.setitem(sys.modules, "anthropic", sdk)


def _install_fake_anthropic_batch(
    monkeypatch: pytest.MonkeyPatch,
    *,
    captured: dict[str, object],
    payload: dict[str, object] | None = None,
    retrievals: list[object | Exception] | None = None,
    create_error: Exception | None = None,
    result_error: object | None = None,
    result_errors: list[object | None] | None = None,
) -> None:
    queued_retrievals = list(retrievals or [])

    class FakeBatches:
        def create(self, **kwargs: object) -> object:
            requests = captured.setdefault("batch_creates", [])
            assert isinstance(requests, list)
            requests.append(kwargs)
            if create_error is not None:
                raise create_error
            batch_number = len(requests)
            return SimpleNamespace(
                id=f"msgbatch-{batch_number}",
                processing_status="in_progress",
                _request_id=f"req-batch-create-{batch_number}",
            )

        def retrieve(self, batch_id: str) -> object:
            batch_ids = captured.setdefault("batch_retrieval_ids", [])
            assert isinstance(batch_ids, list)
            batch_ids.append(batch_id)
            value = queued_retrievals.pop(0)
            if isinstance(value, Exception):
                raise value
            return value

        def results(self, batch_id: str) -> list[object]:
            result_ids = captured.setdefault("batch_results_ids", [])
            assert isinstance(result_ids, list)
            result_ids.append(batch_id)
            captured["batch_results_id"] = batch_id
            creates = captured["batch_creates"]
            assert isinstance(creates, list)
            batch_index = int(batch_id.rsplit("-", 1)[-1]) - 1
            request = creates[batch_index]["requests"][0]
            error_for_result = (
                result_errors[batch_index]
                if result_errors is not None and batch_index < len(result_errors)
                else result_error
            )
            result = (
                SimpleNamespace(type="errored", error=error_for_result)
                if error_for_result is not None
                else SimpleNamespace(
                    type="succeeded",
                    message=_response(payload or {}),
                )
            )
            return [SimpleNamespace(custom_id=request["custom_id"], result=result)]

    class FakeMessages:
        def __init__(self) -> None:
            self.batches = FakeBatches()

    class FakeAnthropic:
        def __init__(self, **kwargs: object) -> None:
            captured["client"] = kwargs
            self.messages = FakeMessages()

    def transform_schema(schema: dict[str, object]) -> dict[str, object]:
        captured["untransformed_schema"] = schema
        transformed = {"type": "object", "additionalProperties": False}
        captured["transformed_schema"] = transformed
        return transformed

    sdk = ModuleType("anthropic")
    sdk.Anthropic = FakeAnthropic
    sdk.transform_schema = transform_schema
    monkeypatch.setitem(sys.modules, "anthropic", sdk)


def _response(payload: dict[str, object]) -> object:
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=json.dumps(payload))],
        usage=_FakeUsage(),
        id="msg-1",
        model="claude-sonnet-test",
        stop_reason="end_turn",
        stop_sequence=None,
        _request_id="req-1",
    )


def test_direct_anthropic_call_uses_messages_structured_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_anthropic(
        monkeypatch,
        captured=captured,
        response=_response({"intent": {"status": "ready"}, "metadata": {"source": "model"}}),
    )

    result = AnthropicMessagesClient(
        api_key="sk-ant-test",
        base_url="https://anthropic.example",
        request_timeout_sec=45.0,
        max_output_tokens=4096,
        max_retries=1,
    ).run(
        role="producer",
        model="claude-sonnet-test",
        prompt="Build the production brief.",
        instructions="Return the requested schema.",
        temperature=0.2,
        output_schema={"type": "object"},
    )

    assert captured["client"] == {
        "api_key": "sk-ant-test",
        "timeout": 45.0,
        "max_retries": 1,
        "base_url": "https://anthropic.example",
    }
    request = captured["request"]
    assert isinstance(request, dict)
    assert request["model"] == "claude-sonnet-test"
    assert request["max_tokens"] == 4096
    assert request["system"] == [
        {
            "type": "text",
            "text": "Return the requested schema.",
            "cache_control": {"type": "ephemeral", "ttl": "1h"},
        }
    ]
    assert request["messages"] == [{"role": "user", "content": "Build the production brief."}]
    assert request["temperature"] == 0.2
    assert request["output_config"] == {
        "format": {
            "type": "json_schema",
            "schema": {"type": "object"},
        }
    }
    assert "tools" not in request
    assert result["intent"] == {"status": "ready"}
    assert result["metadata"]["source"] == "model"
    assert result["metadata"]["provider_request_id"] == "req-1"
    assert result["metadata"]["provider_message_id"] == "msg-1"
    assert result["metadata"]["provider_stop_reason"] == "end_turn"
    assert result["metadata"]["usage"]["input_tokens"] == 240
    assert result["metadata"]["usage"]["output_tokens"] == 60
    assert result["metadata"]["requested_max_output_tokens"] == 4096
    assert result["metadata"]["provider_api_latency_sec"] >= 0.0


def test_direct_anthropic_caches_a_stable_prefix_and_reports_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_anthropic(
        monkeypatch,
        captured=captured,
        response=_response({"intent": {"status": "ready"}}),
    )

    result = AnthropicMessagesClient(api_key="sk-ant-test", prompt_cache_ttl="1h").run(
        role="visual_director",
        model="claude-sonnet-test",
        prompt="combined prompt for non-Anthropic providers",
        cacheable_prompt='{"role":"visual_director","creative_brief":"shared"}',
        dynamic_prompt='{"context":{"clip_id":"clip-001"}}',
        instructions="Return the requested schema.",
        temperature=0.2,
    )

    request = captured["request"]
    assert isinstance(request, dict)
    assert request["system"] == "Return the requested schema."
    content = request["messages"][0]["content"]
    assert content == [
        {
            "type": "text",
            "text": '{"role":"visual_director","creative_brief":"shared"}',
            "cache_control": {"type": "ephemeral", "ttl": "1h"},
        },
        {"type": "text", "text": '{"context":{"clip_id":"clip-001"}}'},
    ]
    assert result["metadata"]["provider_prompt_cache_enabled"] is True
    assert result["metadata"]["provider_prompt_cache_ttl"] == "1h"
    assert result["metadata"]["provider_cache_creation_input_tokens"] == 0
    assert result["metadata"]["provider_cache_read_input_tokens"] == 0
    assert result["metadata"]["provider_uncached_input_tokens"] == 240


def test_direct_anthropic_uses_json_schema_config_for_pydantic_constraints(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class ConstrainedOutput(BaseModel):
        score: float = Field(ge=0, le=1)

    captured: dict[str, object] = {}
    _install_fake_anthropic(
        monkeypatch,
        captured=captured,
        response=_response({"score": 0.75}),
    )

    result = AnthropicMessagesClient(api_key="sk-ant-test").run(
        role="scene_writer",
        model="claude-sonnet-test",
        prompt="Write the scene.",
        instructions="Return the requested schema.",
        temperature=0.2,
        output_model=ConstrainedOutput,
        output_schema=ConstrainedOutput.model_json_schema(),
    )

    request = captured["request"]
    assert isinstance(request, dict)
    assert captured["method"] == "create"
    assert "output_format" not in request
    assert request["output_config"] == {
        "format": {
            "type": "json_schema",
            "schema": {
                "type": "object",
                "properties": {"score": {"type": "number", "maximum": 1, "minimum": 0}},
                "required": ["score"],
            },
        }
    }
    assert result["score"] == 0.75


def test_visual_director_uses_compact_single_clip_schema() -> None:
    original = VisualDirectorAgentOutput.model_json_schema()

    schema = _anthropic_schema(original, role="visual_director")

    serialized = json.dumps(schema)
    assert "VisualDirectorIntentOutput" in serialized
    assert "clip_directions" not in serialized
    assert "prompt" in serialized
    assert "visible_character_ids" in serialized


def test_publisher_uses_compact_role_specific_schema() -> None:
    original = PublisherAgentOutput.model_json_schema()

    schema = _anthropic_schema(original, role="publisher")

    serialized = json.dumps(schema)
    assert "$defs" not in serialized
    assert "$ref" not in serialized
    assert "anyOf" not in serialized
    assert "brief_application" not in serialized
    assert len(serialized) < len(json.dumps(original)) * 3 / 4
    intent = schema["properties"]["intent"]
    original_intent = original["$defs"]["PublisherIntentOutput"]
    assert set(intent["properties"]) == set(original_intent["properties"])
    candidates = intent["properties"]["packaging_candidates"]
    assert "minItems" not in candidates
    assert "maxItems" not in candidates
    assert "packaging_candidates" in intent["required"]
    candidate = candidates["items"]
    original_candidate = original["$defs"]["PublisherPackagingCandidateOutput"]
    assert set(candidate["properties"]) == set(original_candidate["properties"])
    assert "art_direction" in candidate["properties"]
    assert "click_question" in candidate["properties"]
    assert "viewer_promise" in intent["properties"]
    assert _optional_schema_parameter_count(schema) <= 24


def _optional_schema_parameter_count(value: object) -> int:
    if not isinstance(value, dict):
        return 0
    properties = value.get("properties")
    optional = 0
    if isinstance(properties, dict):
        required = value.get("required")
        required_names = set(required) if isinstance(required, list) else set()
        optional += len(set(properties) - required_names)
        optional += sum(_optional_schema_parameter_count(item) for item in properties.values())
    items = value.get("items")
    if isinstance(items, dict):
        optional += _optional_schema_parameter_count(items)
    return optional


def test_direct_anthropic_reports_output_limit_instead_of_malformed_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = _response({"intent": {"status": "incomplete"}})
    response.content = [SimpleNamespace(type="text", text='{"intent":{"title":"cut off')]
    response.stop_reason = "max_tokens"
    captured: dict[str, object] = {}
    _install_fake_anthropic(monkeypatch, captured=captured, response=response)

    with pytest.raises(AnthropicMessagesError, match="4096-token output limit") as raised:
        AnthropicMessagesClient(api_key="sk-ant-test", max_output_tokens=4096).run(
            role="publisher",
            model="claude-sonnet-test",
            prompt="Build the upload package.",
            instructions="Return the requested schema.",
            temperature=0.2,
        )

    assert raised.value.metadata["provider_stop_reason"] == "max_tokens"
    assert raised.value.metadata["requested_max_output_tokens"] == 4096


def test_direct_anthropic_call_sends_attached_images(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_anthropic(
        monkeypatch,
        captured=captured,
        response=_response({"intent": {"status": "ready"}}),
    )
    image = tmp_path / "reference.png"
    image.write_bytes(b"png-reference")

    AnthropicMessagesClient(api_key="sk-ant-test").run(
        role="visual_director",
        model="claude-sonnet-test",
        prompt="Direct this image.",
        instructions="Return the requested schema.",
        temperature=0.2,
        media=(AgentMedia(kind="image", path=str(image)),),
    )

    request = captured["request"]
    assert isinstance(request, dict)
    messages = request["messages"]
    assert isinstance(messages, list)
    content = messages[0]["content"]
    assert content[0] == {"type": "text", "text": "Direct this image."}
    assert content[1] == {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": "image/png",
            "data": base64.b64encode(b"png-reference").decode("ascii"),
        },
    }


def test_direct_anthropic_error_preserves_provider_diagnostics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeRateLimitError(RuntimeError):
        status_code = 429
        request_id = "req-rate-limit"
        response = SimpleNamespace(headers={"retry-after-ms": "1500"})

    captured: dict[str, object] = {}
    _install_fake_anthropic(
        monkeypatch,
        captured=captured,
        error=FakeRateLimitError("rate limited"),
    )

    with pytest.raises(AnthropicMessagesError, match="rate limited") as raised:
        AnthropicMessagesClient(api_key="sk-ant-test", max_retries=0).run(
            role="producer",
            model="claude-sonnet-test",
            prompt="Build a brief.",
            instructions="Return the requested schema.",
            temperature=0.2,
        )

    assert raised.value.metadata["provider_error_type"] == "FakeRateLimitError"
    assert raised.value.metadata["provider_status_code"] == 429
    assert raised.value.metadata["provider_request_id"] == "req-rate-limit"
    assert raised.value.metadata["provider_is_error"] is True
    assert raised.value.metadata["provider_rate_limited"] is True
    assert raised.value.metadata["provider_retry_after_sec"] == 1.5
    assert raised.value.metadata["provider_queue_wait_sec"] >= 0.0


def test_durable_anthropic_submits_once_and_retries_only_batch_retrieval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class ConstrainedOutput(BaseModel):
        score: float = Field(ge=0, le=1)

    captured: dict[str, object] = {}
    _install_fake_anthropic_batch(
        monkeypatch,
        captured=captured,
        payload={"score": 0.75},
        retrievals=[
            RuntimeError("temporary read failure"),
            SimpleNamespace(id="msgbatch-1", processing_status="ended"),
        ],
    )

    result = AnthropicMessagesClient(
        api_key="sk-ant-test",
        durable_requests=True,
        poll_interval_sec=0,
        max_retries=1,
    ).run(
        role="scene_writer",
        model="claude-sonnet-test",
        prompt="Write the scene.",
        instructions="Return the requested schema.",
        temperature=0.2,
        output_model=ConstrainedOutput,
        output_schema=ConstrainedOutput.model_json_schema(),
    )

    creates = captured["batch_creates"]
    assert isinstance(creates, list)
    assert len(creates) == 1
    request = creates[0]["requests"][0]
    assert request["custom_id"].startswith("obify-scene_writer-")
    assert request["params"]["output_config"]["format"]["schema"] == {
        "type": "object",
        "additionalProperties": False,
    }
    client = captured["client"]
    assert isinstance(client, dict)
    assert client["max_retries"] == 0
    assert captured["batch_retrieval_ids"] == ["msgbatch-1", "msgbatch-1"]
    assert captured["batch_results_id"] == "msgbatch-1"
    assert result["score"] == 0.75
    assert result["metadata"]["provider_execution_mode"] == "batch"
    assert result["metadata"]["provider_batch_id"] == "msgbatch-1"
    assert result["metadata"]["provider_poll_count"] == 1
    assert result["metadata"]["provider_poll_retry_count"] == 1
    assert result["metadata"]["provider_delivery_status"] == "confirmed"
    assert result["metadata"]["provider_delivery_unknown"] is False


def test_durable_anthropic_batch_error_includes_provider_reason(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_anthropic_batch(
        monkeypatch,
        captured=captured,
        retrievals=[SimpleNamespace(id="msgbatch-1", processing_status="ended")],
        result_error=SimpleNamespace(
            type="invalid_request_error", message="model does not support structured outputs"
        ),
    )

    with pytest.raises(
        AnthropicMessagesError,
        match="invalid_request_error: model does not support structured outputs",
    ) as raised:
        AnthropicMessagesClient(
            api_key="sk-ant-test",
            durable_requests=True,
            poll_interval_sec=0,
        ).run(
            role="scene_writer",
            model="claude-sonnet-test",
            prompt="Write the scene.",
            instructions="Return the requested schema.",
            temperature=0.2,
            output_schema={"type": "object"},
        )

    assert raised.value.metadata["provider_batch_result_type"] == "errored"
    assert raised.value.metadata["provider_batch_error_type"] == "invalid_request_error"
    assert (
        raised.value.metadata["provider_batch_error_message"]
        == "model does not support structured outputs"
    )
    assert raised.value.metadata["provider_delivery_status"] == "accepted"
    assert raised.value.metadata["provider_delivery_unknown"] is False


def test_durable_anthropic_retries_retryable_terminal_batch_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_anthropic_batch(
        monkeypatch,
        captured=captured,
        payload={"intent": {"status": "ready"}},
        retrievals=[
            SimpleNamespace(id="msgbatch-1", processing_status="ended"),
            SimpleNamespace(id="msgbatch-2", processing_status="ended"),
        ],
        result_errors=[
            SimpleNamespace(type="api_error", message="temporary provider failure"),
            None,
        ],
    )

    result = AnthropicMessagesClient(
        api_key="sk-ant-test",
        durable_requests=True,
        poll_interval_sec=0,
        max_retries=1,
    ).run(
        role="producer",
        model="claude-sonnet-test",
        prompt="Build a brief.",
        instructions="Return the requested schema.",
        temperature=0.2,
    )

    creates = captured["batch_creates"]
    assert isinstance(creates, list)
    assert len(creates) == 2
    assert captured["batch_retrieval_ids"] == ["msgbatch-1", "msgbatch-2"]
    assert captured["batch_results_ids"] == ["msgbatch-1", "msgbatch-2"]
    assert result["intent"] == {"status": "ready"}
    assert result["metadata"]["provider_batch_id"] == "msgbatch-2"
    assert result["metadata"]["provider_batch_retry_count"] == 1
    assert result["metadata"]["provider_delivery_status"] == "confirmed"


def test_durable_anthropic_does_not_resubmit_permanent_terminal_batch_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_anthropic_batch(
        monkeypatch,
        captured=captured,
        retrievals=[SimpleNamespace(id="msgbatch-1", processing_status="ended")],
        result_error=SimpleNamespace(
            type="invalid_request_error",
            message="model does not support structured outputs",
        ),
    )

    with pytest.raises(
        AnthropicMessagesError,
        match="invalid_request_error: model does not support structured outputs",
    ) as raised:
        AnthropicMessagesClient(
            api_key="sk-ant-test",
            durable_requests=True,
            poll_interval_sec=0,
            max_retries=2,
        ).run(
            role="scene_writer",
            model="claude-sonnet-test",
            prompt="Write the scene.",
            instructions="Return the requested schema.",
            temperature=0.2,
            output_schema={"type": "object"},
        )

    creates = captured["batch_creates"]
    assert isinstance(creates, list)
    assert len(creates) == 1
    assert raised.value.metadata["provider_batch_result_type"] == "errored"
    assert raised.value.metadata["provider_batch_terminal_retryable"] is False
    assert raised.value.metadata["provider_batch_retry_count"] == 0


def test_durable_anthropic_does_not_retry_submission_when_delivery_is_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_anthropic_batch(
        monkeypatch,
        captured=captured,
        create_error=ConnectionError("connection dropped during submission"),
    )

    with pytest.raises(AnthropicMessagesError, match="connection dropped") as raised:
        AnthropicMessagesClient(
            api_key="sk-ant-test",
            durable_requests=True,
            poll_interval_sec=0,
            max_retries=3,
        ).run(
            role="producer",
            model="claude-sonnet-test",
            prompt="Build a brief.",
            instructions="Return the requested schema.",
            temperature=0.2,
        )

    creates = captured["batch_creates"]
    assert isinstance(creates, list)
    assert len(creates) == 1
    client = captured["client"]
    assert isinstance(client, dict)
    assert client["max_retries"] == 0
    assert captured.get("batch_retrieval_ids") is None
    assert raised.value.metadata["provider_delivery_status"] == "unknown"
    assert raised.value.metadata["provider_delivery_unknown"] is True


def test_direct_anthropic_rejects_non_json_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    response = _response({"intent": {"status": "ready"}})
    response.content = [SimpleNamespace(type="text", text="not json")]
    _install_fake_anthropic(monkeypatch, captured=captured, response=response)

    with pytest.raises(AnthropicMessagesError, match="structured JSON") as raised:
        AnthropicMessagesClient(api_key="sk-ant-test").run(
            role="producer",
            model="claude-sonnet-test",
            prompt="Build a brief.",
            instructions="Return the requested schema.",
            temperature=0.2,
        )

    assert raised.value.metadata["provider_message_id"] == "msg-1"
    assert raised.value.metadata["provider_request_id"] == "req-1"
    assert raised.value.metadata["provider_is_error"] is True


def test_direct_anthropic_reuses_client_and_can_disable_system_prompt_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_anthropic(
        monkeypatch,
        captured=captured,
        response=_response({"intent": {"status": "ready"}}),
    )
    client = AnthropicMessagesClient(
        api_key="sk-ant-test",
        cache_system_prompt=False,
    )

    for _ in range(2):
        client.run(
            role="producer",
            model="claude-sonnet-test",
            prompt="Build a brief.",
            instructions="Return the requested schema.",
            temperature=0.2,
        )

    assert captured["client_count"] == 1
    requests = captured["requests"]
    assert isinstance(requests, list)
    assert len(requests) == 2
    assert all(request["system"] == "Return the requested schema." for request in requests)


def test_direct_anthropic_applies_role_output_budget_without_extra_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_anthropic(
        monkeypatch,
        captured=captured,
        response=_response({"intent": {"status": "ready"}}),
    )

    result = AnthropicMessagesClient(
        api_key="sk-ant-test",
        max_output_tokens=16_384,
        role_max_output_tokens={"motion_director": 2048},
    ).run(
        role="motion_director",
        model="claude-sonnet-test",
        prompt="Direct the motion.",
        instructions="Return the requested schema.",
        temperature=0.2,
    )

    requests = captured["requests"]
    assert isinstance(requests, list)
    assert len(requests) == 1
    assert requests[0]["max_tokens"] == 2048
    assert result["metadata"]["requested_max_output_tokens"] == 2048


def test_direct_anthropic_limits_shared_concurrency_and_reports_queue_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lock = Lock()
    active_calls = 0
    max_active_calls = 0

    class FakeMessages:
        def create(self, **kwargs: object) -> object:
            del kwargs
            nonlocal active_calls, max_active_calls
            with lock:
                active_calls += 1
                max_active_calls = max(max_active_calls, active_calls)
            try:
                time.sleep(0.03)
                return _response({"intent": {"status": "ready"}})
            finally:
                with lock:
                    active_calls -= 1

    class FakeAnthropic:
        def __init__(self, **kwargs: object) -> None:
            del kwargs
            self.messages = FakeMessages()

    sdk = ModuleType("anthropic")
    sdk.Anthropic = FakeAnthropic
    monkeypatch.setitem(sys.modules, "anthropic", sdk)
    client = AnthropicMessagesClient(
        api_key="sk-ant-test",
        max_concurrent_requests=1,
    )

    def run(index: int) -> dict[str, object]:
        return client.run(
            role="visual_director",
            model="claude-sonnet-test",
            prompt=f"Build visual {index}.",
            instructions="Return JSON.",
            temperature=0.2,
        )

    with ThreadPoolExecutor(max_workers=3) as executor:
        results = tuple(executor.map(run, range(3)))

    assert max_active_calls == 1
    waits = [
        result["metadata"]["provider_queue_wait_sec"]
        for result in results
        if isinstance(result.get("metadata"), dict)
    ]
    assert len(waits) == 3
    assert any(wait > 0.0 for wait in waits)
