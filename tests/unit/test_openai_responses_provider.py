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
from pydantic import BaseModel, ConfigDict, Field

from obify.agents import AgentMedia
from obify.agents.providers.openai import (
    OpenAIResponsesClient,
    OpenAIResponsesError,
)


class _FakeUsage:
    def model_dump(self, *, mode: str) -> dict[str, object]:
        assert mode == "json"
        return {
            "input_tokens": 180,
            "output_tokens": 45,
            "total_tokens": 225,
            "input_tokens_details": {"cached_tokens": 80},
            "output_tokens_details": {"reasoning_tokens": 12},
        }


class _ValidatedOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: dict[str, str]
    metadata: dict[str, object] = Field(default_factory=dict)


def _response(
    payload: object,
    *,
    request_id: str = "req-1",
    response_id: str = "resp-1",
    status: str = "completed",
    error: object | None = None,
) -> object:
    return SimpleNamespace(
        output_text=json.dumps(payload),
        output_parsed=None,
        output=[],
        usage=_FakeUsage(),
        id=response_id,
        model="gpt-test",
        status=status,
        incomplete_details=None,
        error=error,
        service_tier="default",
        _request_id=request_id,
    )


def _install_fake_openai(
    monkeypatch: pytest.MonkeyPatch,
    *,
    captured: dict[str, object],
    responses: list[object] | None = None,
    retrievals: list[object | Exception] | None = None,
    error: Exception | None = None,
) -> None:
    queued = list(responses or [])
    queued_retrievals = list(retrievals or [])

    class FakeResponses:
        def create(self, **kwargs: object) -> object:
            requests = captured.setdefault("requests", [])
            assert isinstance(requests, list)
            requests.append(kwargs)
            if error is not None:
                raise error
            return queued.pop(0)

        def retrieve(self, response_id: str) -> object:
            retrieved_ids = captured.setdefault("retrieved_ids", [])
            assert isinstance(retrieved_ids, list)
            retrieved_ids.append(response_id)
            result = queued_retrievals.pop(0)
            if isinstance(result, Exception):
                raise result
            return result

    class FakeOpenAI:
        def __init__(self, **kwargs: object) -> None:
            captured["client"] = kwargs
            captured["client_count"] = int(captured.get("client_count", 0)) + 1
            self.responses = FakeResponses()

    sdk = ModuleType("openai")
    sdk.OpenAI = FakeOpenAI
    monkeypatch.setitem(sys.modules, "openai", sdk)


def test_direct_openai_call_uses_responses_structured_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_openai(
        monkeypatch,
        captured=captured,
        responses=[_response({"intent": {"status": "ready"}, "metadata": {"source": "model"}})],
    )

    result = OpenAIResponsesClient(
        api_key="sk-test",
        base_url="https://openai.example/v1",
        request_timeout_sec=45.0,
        max_output_tokens=4096,
        max_retries=1,
    ).run(
        role="producer",
        model="gpt-4.1-mini",
        prompt="Build the production brief.",
        instructions="Return the requested schema.",
        temperature=0.2,
        output_schema={"type": "object"},
    )

    assert captured["client"] == {
        "api_key": "sk-test",
        "timeout": 45.0,
        "max_retries": 1,
        "base_url": "https://openai.example/v1",
    }
    requests = captured["requests"]
    assert isinstance(requests, list)
    assert requests == [
        {
            "model": "gpt-4.1-mini",
            "instructions": "Return the requested schema.",
            "input": "Build the production brief.",
            "max_output_tokens": 4096,
            "store": False,
            "temperature": 0.2,
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "obify_producer",
                    "schema": {"type": "object"},
                    "strict": False,
                }
            },
        }
    ]
    assert "tools" not in requests[0]
    assert result["intent"] == {"status": "ready"}
    assert result["metadata"]["source"] == "model"
    assert result["metadata"]["provider_request_id"] == "req-1"
    assert result["metadata"]["provider_response_id"] == "resp-1"
    assert result["metadata"]["provider_response_status"] == "completed"
    assert result["metadata"]["usage"]["input_tokens"] == 180
    assert result["metadata"]["usage"]["output_tokens"] == 45
    assert result["metadata"]["requested_max_output_tokens"] == 4096
    assert result["metadata"]["structured_retry_count"] == 0


def test_direct_openai_call_omits_temperature_for_reasoning_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_openai(
        monkeypatch,
        captured=captured,
        responses=[_response({"intent": {"status": "ready"}})],
    )

    OpenAIResponsesClient(api_key="sk-test").run(
        role="producer",
        model="gpt-5",
        prompt="Build a brief.",
        instructions="Return the requested schema.",
        temperature=0.2,
    )

    requests = captured["requests"]
    assert isinstance(requests, list)
    assert "temperature" not in requests[0]


def test_direct_openai_reuses_sdk_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_openai(
        monkeypatch,
        captured=captured,
        responses=[
            _response({"intent": {"status": "first"}}),
            _response({"intent": {"status": "second"}}),
        ],
    )
    client = OpenAIResponsesClient(api_key="sk-test")

    for _ in range(2):
        client.run(
            role="producer",
            model="gpt-4.1-mini",
            prompt="Build a brief.",
            instructions="Return the requested schema.",
            temperature=0.2,
        )

    assert captured["client_count"] == 1
    requests = captured["requests"]
    assert isinstance(requests, list)
    assert len(requests) == 2


def test_direct_openai_call_sends_attached_images(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_openai(
        monkeypatch,
        captured=captured,
        responses=[_response({"intent": {"status": "ready"}})],
    )
    image = tmp_path / "reference.png"
    image.write_bytes(b"png-reference")

    OpenAIResponsesClient(api_key="sk-test").run(
        role="visual_director",
        model="gpt-4.1-mini",
        prompt="Direct this image.",
        instructions="Return the requested schema.",
        temperature=0.2,
        media=(AgentMedia(kind="image", path=str(image), label="reference"),),
    )

    requests = captured["requests"]
    assert isinstance(requests, list)
    content = requests[0]["input"][0]["content"]
    assert content[0] == {"type": "input_text", "text": "Direct this image."}
    assert content[1] == {"type": "input_text", "text": "Attached image: reference"}
    assert content[2] == {
        "type": "input_image",
        "image_url": (
            "data:image/png;base64," + base64.b64encode(b"png-reference").decode("ascii")
        ),
    }


def test_direct_openai_caches_shared_prompt_prefix_and_reports_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_openai(
        monkeypatch,
        captured=captured,
        responses=[_response({"intent": {"status": "ready"}})],
    )

    result = OpenAIResponsesClient(api_key="sk-test").run(
        role="producer",
        model="gpt-4.1-mini",
        prompt="combined prompt",
        cacheable_prompt="Shared role contract",
        dynamic_prompt="Clip-specific direction",
        instructions="Return the requested schema.",
        temperature=0.2,
    )

    requests = captured["requests"]
    assert isinstance(requests, list)
    assert requests[0]["input"] == "Shared role contract\n\nClip-specific direction"
    assert requests[0]["prompt_cache_key"].startswith("obify:producer:")
    assert requests[0]["prompt_cache_retention"] == "24h"
    assert result["metadata"]["provider_prompt_cache_enabled"] is True
    assert result["metadata"]["provider_prompt_cache_ttl"] == "24h"
    assert result["metadata"]["provider_cache_read_input_tokens"] == 80
    assert result["metadata"]["provider_uncached_input_tokens"] == 100


def test_direct_openai_prompt_cache_key_is_shared_only_for_identical_prefixes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_openai(
        monkeypatch,
        captured=captured,
        responses=[
            _response({"intent": {"status": "first"}}),
            _response({"intent": {"status": "second"}}),
        ],
    )
    client = OpenAIResponsesClient(api_key="sk-test")

    for dynamic_prompt in ("Direction for clip one", "Direction for clip two"):
        client.run(
            role="visual_director",
            model="gpt-4.1-mini",
            prompt="combined prompt",
            cacheable_prompt="Shared visual-director contract",
            dynamic_prompt=dynamic_prompt,
            instructions="Return the requested schema.",
            temperature=0.2,
        )

    requests = captured["requests"]
    assert isinstance(requests, list)
    assert requests[0]["prompt_cache_key"] == requests[1]["prompt_cache_key"]
    assert requests[0]["input"] != requests[1]["input"]


def test_direct_openai_omits_prompt_cache_controls_when_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_openai(
        monkeypatch,
        captured=captured,
        responses=[_response({"intent": {"status": "ready"}})],
    )

    OpenAIResponsesClient(api_key="sk-test", prompt_cache_enabled=False).run(
        role="producer",
        model="gpt-4.1-mini",
        prompt="combined prompt",
        cacheable_prompt="Shared role contract",
        dynamic_prompt="Clip-specific direction",
        instructions="Return the requested schema.",
        temperature=0.2,
    )

    requests = captured["requests"]
    assert isinstance(requests, list)
    assert "prompt_cache_key" not in requests[0]
    assert "prompt_cache_retention" not in requests[0]


def test_direct_openai_call_repairs_locally_invalid_structured_output_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_openai(
        monkeypatch,
        captured=captured,
        responses=[
            _response({"intent": "invalid"}, request_id="req-1"),
            _response({"intent": {"status": "ready"}}, request_id="req-2"),
        ],
    )

    result = OpenAIResponsesClient(api_key="sk-test").run(
        role="producer",
        model="gpt-4.1-mini",
        prompt="Build a brief.",
        instructions="Return the requested schema.",
        temperature=0.2,
        output_model=_ValidatedOutput,
        output_schema=_ValidatedOutput.model_json_schema(),
    )

    requests = captured["requests"]
    assert isinstance(requests, list)
    assert len(requests) == 2
    assert "previous response failed" in requests[1]["input"]
    assert result["intent"] == {"status": "ready"}
    assert result["metadata"]["provider_request_id"] == "req-2"
    assert result["metadata"]["structured_retry_count"] == 1


def test_direct_openai_error_preserves_provider_diagnostics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeRateLimitError(RuntimeError):
        status_code = 429
        request_id = "req-rate-limit"
        response = SimpleNamespace(headers={"retry-after": "2.5"})

    captured: dict[str, object] = {}
    _install_fake_openai(
        monkeypatch,
        captured=captured,
        error=FakeRateLimitError("rate limited"),
    )

    with pytest.raises(OpenAIResponsesError, match="rate limited") as raised:
        OpenAIResponsesClient(api_key="sk-test", max_retries=0).run(
            role="producer",
            model="gpt-4.1-mini",
            prompt="Build a brief.",
            instructions="Return the requested schema.",
            temperature=0.2,
        )

    assert raised.value.metadata["provider_error_type"] == "FakeRateLimitError"
    assert raised.value.metadata["provider_status_code"] == 429
    assert raised.value.metadata["provider_request_id"] == "req-rate-limit"
    assert raised.value.metadata["provider_is_error"] is True
    assert raised.value.metadata["provider_rate_limited"] is True
    assert raised.value.metadata["provider_retry_after_sec"] == 2.5
    assert raised.value.metadata["provider_queue_wait_sec"] >= 0.0


def test_durable_openai_submits_once_and_retries_only_response_retrieval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    accepted = _response({})
    accepted.status = "queued"
    accepted.output_text = ""
    _install_fake_openai(
        monkeypatch,
        captured=captured,
        responses=[accepted],
        retrievals=[
            RuntimeError("temporary read failure"),
            _response({"intent": {"status": "ready"}}),
        ],
    )

    result = OpenAIResponsesClient(
        api_key="sk-test",
        durable_requests=True,
        poll_interval_sec=0,
        max_retries=1,
    ).run(
        role="producer",
        model="gpt-4.1-mini",
        prompt="Build a brief.",
        instructions="Return the requested schema.",
        temperature=0.2,
    )

    requests = captured["requests"]
    assert isinstance(requests, list)
    assert len(requests) == 1
    assert requests[0]["background"] is True
    client = captured["client"]
    assert isinstance(client, dict)
    assert client["max_retries"] == 0
    assert captured["retrieved_ids"] == ["resp-1", "resp-1"]
    assert result["metadata"]["provider_execution_mode"] == "background"
    assert result["metadata"]["provider_response_id"] == "resp-1"
    assert result["metadata"]["provider_poll_count"] == 1
    assert result["metadata"]["provider_poll_retry_count"] == 1
    assert result["metadata"]["provider_delivery_status"] == "confirmed"


def test_durable_openai_retries_retryable_terminal_background_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_openai(
        monkeypatch,
        captured=captured,
        responses=[
            _response({}, response_id="resp-failed", status="queued"),
            _response({}, response_id="resp-ok", status="queued"),
        ],
        retrievals=[
            _response(
                {},
                response_id="resp-failed",
                status="failed",
                error=SimpleNamespace(code="server_error", message="temporary provider failure"),
            ),
            _response({"intent": {"status": "ready"}}, response_id="resp-ok"),
        ],
    )

    result = OpenAIResponsesClient(
        api_key="sk-test",
        durable_requests=True,
        poll_interval_sec=0,
        max_retries=1,
    ).run(
        role="motion_director",
        model="gpt-4.1-mini",
        prompt="Plan motion.",
        instructions="Return the requested schema.",
        temperature=0.2,
    )

    requests = captured["requests"]
    assert isinstance(requests, list)
    assert len(requests) == 2
    assert captured["retrieved_ids"] == ["resp-failed", "resp-ok"]
    assert result["intent"] == {"status": "ready"}
    assert result["metadata"]["provider_response_id"] == "resp-ok"
    assert result["metadata"]["provider_poll_count"] == 2
    assert result["metadata"]["provider_background_retry_count"] == 1
    assert result["metadata"]["provider_delivery_status"] == "confirmed"


def test_durable_openai_does_not_retry_submission_when_delivery_is_unknown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_openai(
        monkeypatch,
        captured=captured,
        error=ConnectionError("connection dropped during submission"),
    )

    with pytest.raises(OpenAIResponsesError, match="connection dropped") as raised:
        OpenAIResponsesClient(
            api_key="sk-test",
            durable_requests=True,
            poll_interval_sec=0,
            max_retries=3,
        ).run(
            role="producer",
            model="gpt-4.1-mini",
            prompt="Build a brief.",
            instructions="Return the requested schema.",
            temperature=0.2,
        )

    requests = captured["requests"]
    assert isinstance(requests, list)
    assert len(requests) == 1
    client = captured["client"]
    assert isinstance(client, dict)
    assert client["max_retries"] == 0
    assert captured.get("retrieved_ids") is None
    assert raised.value.metadata["provider_delivery_status"] == "unknown"
    assert raised.value.metadata["provider_delivery_unknown"] is True


def test_durable_openai_does_not_resubmit_permanent_terminal_background_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_openai(
        monkeypatch,
        captured=captured,
        responses=[_response({}, response_id="resp-bad", status="queued")],
        retrievals=[
            _response(
                {},
                response_id="resp-bad",
                status="failed",
                error=SimpleNamespace(
                    code="invalid_request_error",
                    message="model does not support this request",
                ),
            )
        ],
    )

    with pytest.raises(
        OpenAIResponsesError,
        match="invalid_request_error: model does not support this request",
    ) as raised:
        OpenAIResponsesClient(
            api_key="sk-test",
            durable_requests=True,
            poll_interval_sec=0,
            max_retries=2,
        ).run(
            role="motion_director",
            model="gpt-4.1-mini",
            prompt="Plan motion.",
            instructions="Return the requested schema.",
            temperature=0.2,
        )

    requests = captured["requests"]
    assert isinstance(requests, list)
    assert len(requests) == 1
    assert raised.value.metadata["provider_response_id"] == "resp-bad"
    assert raised.value.metadata["provider_response_status"] == "failed"
    assert raised.value.metadata["provider_terminal_retryable"] is False
    assert raised.value.metadata["provider_error_code"] == "invalid_request_error"
    assert raised.value.metadata["provider_error_message"] == "model does not support this request"
    assert raised.value.metadata["provider_background_retry_count"] == 0


def test_direct_openai_applies_role_output_budget_without_extra_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    _install_fake_openai(
        monkeypatch,
        captured=captured,
        responses=[_response({"intent": {"status": "ready"}})],
    )

    result = OpenAIResponsesClient(
        api_key="sk-test",
        max_output_tokens=16_384,
        role_max_output_tokens={"publisher": 3072},
    ).run(
        role="publisher",
        model="gpt-4.1-mini",
        prompt="Package the episode.",
        instructions="Return the requested schema.",
        temperature=0.2,
    )

    requests = captured["requests"]
    assert isinstance(requests, list)
    assert len(requests) == 1
    assert requests[0]["max_output_tokens"] == 3072
    assert result["metadata"]["requested_max_output_tokens"] == 3072


def test_direct_openai_does_not_retry_malformed_provider_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}
    malformed = _response({"intent": {"status": "ignored"}})
    malformed.output_text = "not json"
    _install_fake_openai(
        monkeypatch,
        captured=captured,
        responses=[
            malformed,
            _response({"intent": {"status": "would-have-succeeded"}}),
        ],
    )

    with pytest.raises(OpenAIResponsesError, match="valid structured JSON"):
        OpenAIResponsesClient(api_key="sk-test").run(
            role="producer",
            model="gpt-4.1-mini",
            prompt="Build a brief.",
            instructions="Return the requested schema.",
            temperature=0.2,
            output_model=_ValidatedOutput,
            output_schema=_ValidatedOutput.model_json_schema(),
        )

    requests = captured["requests"]
    assert isinstance(requests, list)
    assert len(requests) == 1


def test_direct_openai_limits_shared_concurrency_and_reports_queue_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lock = Lock()
    active_calls = 0
    max_active_calls = 0

    class FakeResponses:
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

    class FakeOpenAI:
        def __init__(self, **kwargs: object) -> None:
            del kwargs
            self.responses = FakeResponses()

    sdk = ModuleType("openai")
    sdk.OpenAI = FakeOpenAI
    monkeypatch.setitem(sys.modules, "openai", sdk)
    client = OpenAIResponsesClient(
        api_key="sk-test",
        max_concurrent_requests=1,
    )

    def run(index: int) -> dict[str, object]:
        return client.run(
            role="visual_director",
            model="gpt-4.1-mini",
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
