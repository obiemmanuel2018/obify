from __future__ import annotations

import queue
import threading
from dataclasses import replace
from time import monotonic
from typing import Any

from obify.agents.base import AgentInput, AgentResult, AgentRole, CreativeAgent
from obify.agents.contracts import AgentContractError


def run_agent_with_timeout(agent: CreativeAgent, inputs: AgentInput, *, timeout_sec: float) -> AgentResult:
    """Run an agent with a hard timeout so providers cannot freeze a pipeline stage."""

    results: queue.Queue[AgentResult | BaseException] = queue.Queue(maxsize=1)
    started_at = monotonic()

    def target() -> None:
        try:
            results.put(agent.run(inputs))
        except BaseException as exc:  # pragma: no cover - defensive around provider SDK failures.
            results.put(exc)

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    try:
        result = results.get(timeout=timeout_sec)
    except queue.Empty as exc:
        raise TimeoutError(f"{inputs.role} agent timed out after {timeout_sec:g}s") from exc
    if isinstance(result, BaseException):
        raise result
    if not isinstance(result, AgentResult):
        raise AgentContractError(f"{inputs.role} agent must return AgentResult.")
    return replace(
        result,
        metadata={
            **result.metadata,
            "runtime_timeout_sec": float(timeout_sec),
            "runtime_elapsed_sec": round(monotonic() - started_at, 3),
        },
    )


DEFAULT_AGENT_TIMEOUT_SEC = 1800.0
MAX_AGENT_TIMEOUT_SEC = 7200.0


def agent_timeout_sec(settings: dict[str, Any], role: AgentRole, *, default: float = DEFAULT_AGENT_TIMEOUT_SEC) -> float:
    agents = settings.get("agents")
    raw: object = None
    if isinstance(agents, dict):
        # Advanced/internal escape hatch. Normal channel YAML should not expose per-role timeouts.
        timeouts = agents.get("timeouts")
        if isinstance(timeouts, dict):
            raw = timeouts.get(f"{role}_sec")
        raw = raw if raw is not None else agents.get(f"{role}_timeout_sec")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return min(MAX_AGENT_TIMEOUT_SEC, max(0.01, float(raw)))
    return default


def agent_fallback_policy(settings: dict[str, Any]) -> str:
    agents = settings.get("agents")
    if not isinstance(agents, dict):
        return "block"
    explicit = agents.get("fallback_policy")
    if explicit in {"block", "warn"}:
        return explicit
    return "block"
