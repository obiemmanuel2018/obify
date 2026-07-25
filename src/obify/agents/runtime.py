from __future__ import annotations

import queue
import threading
from dataclasses import replace
from time import monotonic
from typing import Any
from uuid import uuid4

from obify.agents.base import AgentInput, AgentResult, CreativeAgent
from obify.agents.contracts import AgentContractError


_CANCEL_POLL_SECONDS = 0.2


def run_agent_with_timeout(
    agent: CreativeAgent, inputs: AgentInput, *, timeout_sec: float
) -> AgentResult:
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
    deadline = started_at + timeout_sec
    while True:
        remaining = deadline - monotonic()
        if remaining <= 0:
            error = TimeoutError(f"{inputs.role} agent timed out after {timeout_sec:g}s")
            error.metadata = {  # type: ignore[attr-defined]
                "agent_call_id": str(uuid4()),
                "agent_status": "timed_out",
                "role": inputs.role,
                "provider": getattr(agent, "provider", None),
                "model": getattr(agent, "model", None),
                "runtime_timeout_sec": float(timeout_sec),
                "runtime_elapsed_sec": round(monotonic() - started_at, 3),
                "latency_sec": round(monotonic() - started_at, 3),
            }
            raise error
        try:
            result = results.get(timeout=min(_CANCEL_POLL_SECONDS, remaining))
            break
        except queue.Empty:
            continue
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


def agent_timeout_sec(
    settings: dict[str, Any], *, default: float = DEFAULT_AGENT_TIMEOUT_SEC
) -> float:
    """Return the single timeout applied to every configured agent role."""

    agents = settings.get("agents")
    raw: object = agents.get("timeout_sec") if isinstance(agents, dict) else None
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
