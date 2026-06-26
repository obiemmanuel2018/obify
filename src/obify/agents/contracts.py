from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from obify.agents.base import AgentResult, AgentRole


class AgentContractError(ValueError):
    """Raised when an agent response cannot be safely mapped into a domain contract."""


def validated_intent(
    result: AgentResult,
    *,
    role: AgentRole,
    required_keys: Iterable[str] = (),
    allow_empty: bool = False,
) -> dict[str, Any]:
    """Return validated agent intent before a stage maps it into a domain model."""

    if result.has_errors:
        raise AgentContractError(f"{role} agent returned error messages.")
    intent = result.intent
    if not isinstance(intent, dict):
        raise AgentContractError(f"{role} agent intent must be an object.")
    if not allow_empty and not intent:
        raise AgentContractError(f"{role} agent intent is empty.")
    missing = tuple(key for key in required_keys if key not in intent or intent[key] in (None, "", [], {}))
    if missing:
        raise AgentContractError(f"{role} agent intent missing required key(s): {', '.join(missing)}.")
    return dict(intent)


def agent_trace_metadata(result: AgentResult, *, role: AgentRole, source: str) -> dict[str, Any]:
    """Small audit payload stages can attach to their domain contract metadata."""

    return {
        "agent_role": role,
        "agent_source": source,
        "agent_confidence": result.confidence,
        "agent_message_codes": tuple(message.code for message in result.messages if message.code),
    }


def agent_failure_diagnostic(
    result: AgentResult,
    *,
    role: AgentRole,
    source: str,
    error: AgentContractError | Exception,
    stage: str,
    fallback: str,
) -> dict[str, Any]:
    """Creator-facing diagnostic for rejected agent output."""

    return {
        "stage": stage,
        "role": role,
        "source": source,
        "status": "rejected",
        "message": f"Obify rejected the {role} agent output and used {fallback}.",
        "reason": str(error),
        "fallback": fallback,
        "confidence": result.confidence,
        "notes": tuple(result.notes),
        "messages": tuple(
            {"level": item.level, "code": item.code, "message": item.message}
            for item in result.messages
        ),
        "metadata": dict(result.metadata),
    }
