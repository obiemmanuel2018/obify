from __future__ import annotations

import time

import pytest

from obify.agents import AgentInput, AgentResult
from obify.agents.runtime import (
    DEFAULT_AGENT_TIMEOUT_SEC,
    agent_timeout_sec,
    run_agent_with_timeout,
)


class _ImmediateAgent:
    name = "immediate-agent"
    role = "publisher"

    def run(self, inputs: AgentInput) -> AgentResult:
        return AgentResult(intent={"role": inputs.role})


class _SlowAgent:
    name = "slow-agent"
    role = "publisher"

    def run(self, inputs: AgentInput) -> AgentResult:
        del inputs
        time.sleep(0.1)
        return AgentResult()


def test_agent_timeout_uses_one_general_setting() -> None:
    settings = {"agents": {"timeout_sec": 275, "timeouts": {"publisher_sec": 0.01}}}

    assert agent_timeout_sec(settings) == 275.0
    assert agent_timeout_sec({}) == DEFAULT_AGENT_TIMEOUT_SEC


def test_agent_runtime_records_timeout_ownership_and_elapsed_time() -> None:
    result = run_agent_with_timeout(
        _ImmediateAgent(),
        AgentInput(role="publisher", task="Package the episode."),
        timeout_sec=2.0,
    )

    assert result.metadata["runtime_timeout_sec"] == 2.0
    assert result.metadata["runtime_elapsed_sec"] >= 0.0


def test_agent_runtime_raises_role_specific_timeout() -> None:
    with pytest.raises(TimeoutError, match="publisher agent timed out after 0.01s"):
        run_agent_with_timeout(
            _SlowAgent(),
            AgentInput(role="publisher", task="Package the episode."),
            timeout_sec=0.01,
        )
