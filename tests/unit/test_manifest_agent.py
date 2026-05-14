from __future__ import annotations

import sys
import types
import os

import pytest
from pydantic import BaseModel

from obify.core.manifest.agent import (
    ManifestAgentError,
    call_typed_tool_agent,
    extract_token_usage,
    normalise_model_identifier,
    provider_env_var,
)
from obify.core.settings import AgentApiKeyEnvSettings, AgentSettings, Settings


class TinyResponse(BaseModel):
    name: str


class _FakeAgent:
    def __init__(self, responses):
        self._responses = list(responses)

    def invoke(self, payload):
        if not self._responses:
            raise AssertionError("fake agent called too many times")
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def test_langchain_agent_returns_structured_model(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("OBIFY_OPENAI_KEY", "sk-test")
    calls = []

    def fake_create_agent(*, model, tools, response_format):
        calls.append((model, tools, response_format))
        return _FakeAgent([{"structured_response": TinyResponse(name="ok")}])

    _install_fake_langchain(monkeypatch, fake_create_agent)

    result = call_typed_tool_agent(
        system_prompt="system",
        user_message="user",
        tool_name="submit_tiny",
        tool_description="Submit tiny.",
        response_model=TinyResponse,
        settings=Settings(agent=AgentSettings(
            model="gpt-5.4",
            api_key_env=AgentApiKeyEnvSettings(openai="OBIFY_OPENAI_KEY"),
        )),
    )

    assert result == TinyResponse(name="ok")
    assert calls == [("openai:gpt-5.4", [], TinyResponse)]
    assert "OPENAI_API_KEY" not in os.environ


def test_langchain_agent_reports_token_usage(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    usage_records = []
    _install_fake_langchain(
        monkeypatch,
        lambda **kwargs: _FakeAgent([{
            "structured_response": {"name": "ok"},
            "messages": [{
                "usage_metadata": {
                    "input_tokens": 11,
                    "output_tokens": 7,
                    "total_tokens": 18,
                },
            }],
        }]),
    )

    result = call_typed_tool_agent(
        system_prompt="system",
        user_message="user",
        tool_name="submit_tiny",
        tool_description="Submit tiny.",
        response_model=TinyResponse,
        settings=Settings(agent=AgentSettings(model="openai:gpt-5.4")),
        usage_cb=usage_records.append,
    )

    assert result == TinyResponse(name="ok")
    assert usage_records[0].input_tokens == 11
    assert usage_records[0].output_tokens == 7
    assert usage_records[0].total_tokens == 18


def test_extract_token_usage_supports_provider_token_usage_shape():
    usage = extract_token_usage({
        "response_metadata": {
            "token_usage": {
                "prompt_tokens": 5,
                "completion_tokens": 3,
            },
        },
    })

    assert usage is not None
    assert usage.input_tokens == 5
    assert usage.output_tokens == 3
    assert usage.total_tokens == 8


def test_langchain_agent_validates_structured_dict(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    _install_fake_langchain(
        monkeypatch,
        lambda **kwargs: _FakeAgent([{"structured_response": {"name": "ok"}}]),
    )

    result = call_typed_tool_agent(
        system_prompt="system",
        user_message="user",
        tool_name="submit_tiny",
        tool_description="Submit tiny.",
        response_model=TinyResponse,
        settings=Settings(agent=AgentSettings(model="openai:gpt-5.4")),
    )

    assert result == TinyResponse(name="ok")


def test_langchain_agent_retries_invalid_structured_response(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    responses = [
        {"structured_response": {"bad": "shape"}},
        {"structured_response": {"name": "fixed"}},
    ]
    _install_fake_langchain(
        monkeypatch,
        lambda **kwargs: _FakeAgent([responses.pop(0)]),
    )

    result = call_typed_tool_agent(
        system_prompt="system",
        user_message="user",
        tool_name="submit_tiny",
        tool_description="Submit tiny.",
        response_model=TinyResponse,
        settings=Settings(agent=AgentSettings(model="openai:gpt-5.4")),
    )

    assert result == TinyResponse(name="fixed")


def test_langchain_agent_retries_parse_failure(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    agent = _FakeAgent([
        ValueError(
            "Failed to parse structured output for tool 'submit_tiny': "
            "Extra data: line 2 column 1 (char 928)"
        ),
        {"structured_response": {"name": "fixed"}},
    ])
    _install_fake_langchain(monkeypatch, lambda **kwargs: agent)

    result = call_typed_tool_agent(
        system_prompt="system",
        user_message="user",
        tool_name="submit_tiny",
        tool_description="Submit tiny.",
        response_model=TinyResponse,
        settings=Settings(agent=AgentSettings(model="openai:gpt-5.4")),
    )

    assert result == TinyResponse(name="fixed")


def test_langchain_agent_missing_structured_response_raises(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    _install_fake_langchain(
        monkeypatch,
        lambda **kwargs: _FakeAgent([{"messages": []}]),
    )

    with pytest.raises(ManifestAgentError, match="structured_response"):
        call_typed_tool_agent(
            system_prompt="system",
            user_message="user",
            tool_name="submit_tiny",
            tool_description="Submit tiny.",
            response_model=TinyResponse,
            settings=Settings(agent=AgentSettings(model="openai:gpt-5.4")),
        )


def test_model_identifier_helpers():
    assert normalise_model_identifier("claude-sonnet-4-6") == "anthropic:claude-sonnet-4-6"
    assert normalise_model_identifier("gpt-5.4") == "openai:gpt-5.4"
    assert normalise_model_identifier("openai:gpt-5.4") == "openai:gpt-5.4"
    assert provider_env_var("openai:gpt-5.4") == "OPENAI_API_KEY"
    assert provider_env_var("anthropic:claude-sonnet-4-6") == "ANTHROPIC_API_KEY"


def _install_fake_langchain(monkeypatch, create_agent):
    langchain_module = types.ModuleType("langchain")
    agents_module = types.ModuleType("langchain.agents")
    agents_module.create_agent = create_agent
    langchain_module.agents = agents_module
    monkeypatch.setitem(sys.modules, "langchain", langchain_module)
    monkeypatch.setitem(sys.modules, "langchain.agents", agents_module)
