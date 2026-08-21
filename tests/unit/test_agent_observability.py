from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from obify.agents import AgentInput, AgentResult, agent_failure_diagnostic, agent_trace_metadata
from obify.agents.base import MODEL_BACKED_AGENT_ROLES
from obify.agents.providers.role_agent import (
    ModelRoleAgent,
    instructions_for_input,
    prompt_for_input,
    prompt_sections_for_input,
)
from obify.agents.runtime import run_agent_with_timeout
from obify.app.cli import commands as commands_module
from obify.pipeline.contracts.state import PipelineState
from obify.quality.agent_latency import build_agent_latency_report
from obify.quality.plan_cost import _report as build_plan_cost_report


class _SuccessfulClient:
    def run(self, **_kwargs: object) -> dict[str, object]:
        return {
            "intent": {"title": "Measured output"},
            "metadata": {
                "usage": {"input_tokens": 120, "output_tokens": 30},
                "cost_usd": 0.004,
                "provider_prompt_cache_enabled": True,
                "provider_prompt_cache_ttl": "1h",
                "provider_cache_creation_input_tokens": 100,
                "provider_cache_read_input_tokens": 20,
                "provider_uncached_input_tokens": 40,
            },
        }


class _CapturingClient:
    def __init__(self) -> None:
        self.instructions: list[str] = []

    def run(self, **kwargs: object) -> dict[str, object]:
        self.instructions.append(str(kwargs["instructions"]))
        return {"intent": {"title": "Measured output"}}


class _PromptSectionCapturingClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def run(self, **kwargs: object) -> dict[str, object]:
        self.calls.append(kwargs)
        return {"intent": {"title": "Measured output"}}

class _FailingClient:
    def run(self, **_kwargs: object) -> dict[str, object]:
        raise RuntimeError("transport failed")


class _SlowAgent:
    name = "slow"
    role = "publisher"
    provider = "anthropic"
    model = "claude-test"

    def run(self, inputs: AgentInput) -> AgentResult:
        import time

        del inputs
        time.sleep(0.1)
        return AgentResult()


def test_provider_boundary_records_request_response_and_timing_metadata() -> None:
    agent = ModelRoleAgent(
        role="publisher",
        model="claude-test",
        client=_SuccessfulClient(),
        provider="anthropic",
    )

    result = agent.run(AgentInput(role="publisher", task="Package this episode."))

    assert result.metadata["agent_status"] == "succeeded"
    assert result.metadata["agent_call_id"]
    assert result.metadata["provider"] == "anthropic"
    assert result.metadata["prompt_chars"] > 0
    assert result.metadata["instructions_chars"] > 0
    assert result.metadata["request_chars"] > result.metadata["prompt_chars"]
    assert result.metadata["response_chars"] > 0
    assert result.metadata["provider_latency_sec"] >= 0.0
    assert result.metadata["response_parse_sec"] >= 0.0

    assert result.metadata["usage"] == {"input_tokens": 120, "output_tokens": 30}
    trace = agent_trace_metadata(result, role="publisher", source="publisher_agent")
    assert trace["agent_prompt_cache_enabled"] is True
    assert trace["agent_prompt_cache_ttl"] == "1h"
    assert trace["agent_cache_creation_input_tokens"] == 100
    assert trace["agent_cache_read_input_tokens"] == 20
    assert trace["agent_uncached_input_tokens"] == 40


def test_provider_appends_only_matching_channel_prompt_override() -> None:
    client = _CapturingClient()
    agent = ModelRoleAgent(
        role="publisher",
        model="claude-test",
        client=client,
        provider="anthropic",
    )
    settings = {
        "agents": {
            "prompt_overrides": {
                "publisher": "  Package this channel with dry wit.  ",
                "scene_writer": "This belongs to another role.",
            }
        }
    }

    agent.run(AgentInput(role="publisher", task="Package this episode.", context={"settings": settings}))

    instructions = client.instructions[0]
    assert "Role guidance:" in instructions
    assert "Channel-specific guidance for publisher:" in instructions
    assert "Package this channel with dry wit." in instructions
    assert "This belongs to another role." not in instructions
    assert "cannot override the output schema" in instructions


def test_provider_ignores_blank_channel_prompt_override() -> None:
    baseline = instructions_for_input(AgentInput(role="publisher", task="Package this episode."))
    with_blank = instructions_for_input(
        AgentInput(
            role="publisher",
            task="Package this episode.",
            context={"settings": {"agents": {"prompt_overrides": {"publisher": "  "}}}},
        )
    )

    assert with_blank == baseline

def test_provider_prompt_keeps_creative_settings_and_drops_runtime_configuration() -> None:
    prompt = prompt_for_input(
        AgentInput(
            role="scene_writer",
            task="Plan an episode.",
            context={
                "settings": {
                    "audience": "first-time founders",
                    "target_duration_sec": 480,
                    "visual_identity": {"style": "editorial"},
                    "agents": {"roles": {"scene_writer": True}, "prompt_overrides": {"scene_writer": "Channel direction."}},
                    "models": {"creative": {"model": "secret-routing-detail"}},
                    "generation_policy": {"image": {"enabled": True}},
                    "motion": {"provider": "fal"},
                },
                "episode": {"title": "The hidden deadline"},
            },
        )
    )

    payload = json.loads(prompt)
    settings = payload["context"]["settings"]
    assert settings == {
        "audience": "first-time founders",
        "target_duration_sec": 480,
        "visual_identity": {"style": "editorial"},
    }
    assert payload["context"]["episode"] == {"title": "The hidden deadline"}


def test_prompt_sections_cache_shared_agent_inputs_for_every_model_role() -> None:
    for role in MODEL_BACKED_AGENT_ROLES:
        first = prompt_sections_for_input(
            AgentInput(role=role, task="Make the assigned decision.", context={"clip_id": "one"})
        )
        second = prompt_sections_for_input(
            AgentInput(role=role, task="Make the assigned decision.", context={"clip_id": "two"})
        )

        assert first.cacheable_prefix == second.cacheable_prefix
        assert first.dynamic_suffix != second.dynamic_suffix
        assert role in first.cacheable_prefix


def test_model_role_agent_passes_prompt_sections_to_every_provider() -> None:
    client = _PromptSectionCapturingClient()
    agent = ModelRoleAgent(
        role="publisher",
        model="claude-test",
        client=client,
        provider="anthropic",
    )

    agent.run(AgentInput(role="publisher", task="Package this episode.", context={"scene": "one"}))

    assert client.calls[0]["cacheable_prompt"]
    assert client.calls[0]["dynamic_prompt"]


def test_prompt_cache_configuration_accepts_legacy_and_explicit_values() -> None:
    assert commands_module._prompt_cache_configuration(True) == (True, "1h", "24h")
    assert commands_module._prompt_cache_configuration(False) == (False, "1h", "24h")
    assert commands_module._prompt_cache_configuration(
        {"enabled": True, "ttl": "5m", "openai_retention": "24h"}
    ) == (True, "5m", "24h")
    with pytest.raises(Exception, match="prompt_cache.ttl"):
        commands_module._prompt_cache_configuration({"enabled": True, "ttl": "forever"})
    with pytest.raises(Exception, match="prompt_cache.openai_retention"):
        commands_module._prompt_cache_configuration(
            {"enabled": True, "openai_retention": "1h"}
        )


def test_provider_failure_metadata_is_available_to_pipeline_diagnostics() -> None:
    agent = ModelRoleAgent(
        role="publisher",
        model="claude-test",
        client=_FailingClient(),
        provider="anthropic",
    )

    with pytest.raises(RuntimeError, match="transport failed") as raised:
        agent.run(AgentInput(role="publisher", task="Package this episode."))

    diagnostic = agent_failure_diagnostic(
        AgentResult(),
        role="publisher",
        source="publisher_agent",
        error=raised.value,
        stage="publish",
        fallback="deterministic package",
    )
    metadata = diagnostic["metadata"]
    assert metadata["agent_status"] == "failed"
    assert metadata["agent_call_id"]
    assert metadata["provider"] == "anthropic"
    assert metadata["latency_sec"] >= 0.0


def test_runtime_timeout_exposes_failed_call_metadata() -> None:
    with pytest.raises(TimeoutError) as raised:
        run_agent_with_timeout(
            _SlowAgent(),
            AgentInput(role="publisher", task="Package this episode."),
            timeout_sec=0.01,
        )

    metadata = raised.value.metadata  # type: ignore[attr-defined]
    assert metadata["agent_status"] == "timed_out"
    assert metadata["provider"] == "anthropic"
    assert metadata["model"] == "claude-test"
    assert metadata["runtime_elapsed_sec"] >= 0.01


def test_latency_report_accepts_generic_latency_and_deduplicates_call_ids() -> None:
    trace = {
        "agent_call_id": "call-1",
        "agent_status": "succeeded",
        "role": "scene_writer",
        "provider": "anthropic",
        "model": "claude-test",
        "latency_sec": 4.2,
        "provider_latency_sec": 4.0,
        "provider_api_latency_sec": 3.8,
        "request_chars": 2200,
        "usage": {"input_tokens": 200, "output_tokens": 50},
        "cost_usd": 0.0123,
    }
    timed_out = {
        "agent_call_id": "call-2",
        "agent_status": "timed_out",
        "role": "scene_writer",
        "provider": "anthropic",
        "latency_sec": 0.5,
    }
    state = PipelineState(
        artifacts={
            "first": {"metadata": trace},
            "duplicate": {"metadata": {**trace, "agent_role": "producer"}},
            "diagnostic": {"metadata": timed_out},
        }
    )

    report = build_agent_latency_report(SimpleNamespace(episode_id="ep-1"), state)

    assert report["agent_call_count"] == 2
    assert report["failed_call_count"] == 1
    assert report["total_agent_latency_sec"] == 4.7
    assert report["total_provider_api_latency_sec"] == 3.8
    assert report["total_tokens"] == 250
    assert report["known_cost_usd"] == 0.0123
    assert report["usage_reported_call_count"] == 1
    assert report["prompt_size_reported_call_count"] == 1


def test_plan_cost_report_deduplicates_shared_call_ids() -> None:
    shared = {
        "call_id": "plan-call-1",
        "stage": "production_brief",
        "role": "producer",
        "provider": "anthropic",
        "input_tokens": 200,
        "output_tokens": 50,
        "total_tokens": 250,
        "estimated_cost_usd": 0.0123,
        "cost_source": "provider_reported",
    }

    report = build_plan_cost_report(
        SimpleNamespace(episode_id="ep-1"),
        [
            shared,
            {**shared, "stage": "retention", "role": "retention_director"},
            {**shared, "stage": "editorial", "role": "story_editor"},
        ],
        status="complete",
    )

    assert report["item_count"] == 1
    assert report["token_usage_item_count"] == 1
    assert report["known_cost_usd"] == 0.0123
    assert report["items"][0]["call_id"] == "plan-call-1"


def test_role_output_budgets_honor_specific_overrides_and_explicit_global_limit() -> None:
    config = {
        "roles": {
            "scene_writer": True,
            "publisher": True,
            "motion_director": {"max_output_tokens": 2048},
        },
        "model_roles": {
            "publisher": {"max_output_tokens": 3584},
        },
    }

    defaults = commands_module._agent_role_output_token_limits(
        config,
        global_limit_is_explicit=False,
    )
    explicit_global = commands_module._agent_role_output_token_limits(
        config,
        global_limit_is_explicit=True,
    )

    assert defaults == {
        "scene_writer": 12_288,
        "publisher": 3584,
        "motion_director": 2048,
    }
    assert explicit_global == {
        "publisher": 3584,
        "motion_director": 2048,
    }


def test_new_channel_defaults_route_high_impact_roles_and_role_budgets() -> None:
    settings = commands_module._channel_config(
        channel_id="quality-channel",
        name="Quality Channel",
    )
    system_settings = SimpleNamespace(
        providers=SimpleNamespace(
            openai=SimpleNamespace(api_key="sk-test"),
            anthropic=SimpleNamespace(api_key=None),
        )
    )

    registry = commands_module._v2_agent_registry_for_settings(settings, system_settings)

    assert registry is not None
    script = registry.require("scene_writer")
    script = registry.require("scene_writer")
    visual = registry.require("visual_director")
    publisher = registry.require("publisher")
    motion = registry.require("motion_director")
    assert script.model == "gpt-4.1"
    assert script.model == "gpt-4.1"
    assert visual.model == "gpt-4.1"
    assert publisher.model == "gpt-4.1"
    assert motion.model == "gpt-4.1-mini"
    assert script.client is visual.client is publisher.client is motion.client
    assert script.client.role_max_output_tokens["scene_writer"] == 12_288
    assert script.client.role_max_output_tokens["scene_writer"] == 12_288
    assert script.client.role_max_output_tokens["visual_director"] == 8_192
    assert script.client.role_max_output_tokens["publisher"] == 12_288
    assert script.client.role_max_output_tokens["motion_director"] == 3_072
    assert script.client.max_concurrent_requests == 4
    assert settings["agents"]["max_concurrent_requests"] == 4
    assert settings["agents"]["roles"]["producer"] is True
    assert settings["agents"]["roles"]["story_editor"] is True
    assert settings["agents"]["roles"]["retention_director"] is True


def test_existing_agent_config_keeps_direct_provider_defaults() -> None:
    settings = {
        "agents": {
            "provider": "openai",
            "model": "gpt-4.1-mini",
            "roles": {"publisher": True},
        }
    }
    system_settings = SimpleNamespace(
        providers=SimpleNamespace(
            openai=SimpleNamespace(api_key="sk-test"),
            anthropic=SimpleNamespace(api_key=None),
        )
    )

    registry = commands_module._v2_agent_registry_for_settings(settings, system_settings)

    assert registry is not None
    assert registry.require("publisher").client.max_concurrent_requests == 4


def test_models_creative_can_override_shared_provider_limit() -> None:
    settings = {
        "models": {
            "creative": {
                "max_concurrent_requests": 2,
                "durable_requests": False,
                "poll_interval_sec": 2.5,
            }
        },
    }

    merged = commands_module._merged_agent_config(
        settings,
        {"max_concurrent_requests": 4},
    )

    assert merged["max_concurrent_requests"] == 2
    assert merged["durable_requests"] is False
    assert merged["poll_interval_sec"] == 2.5
