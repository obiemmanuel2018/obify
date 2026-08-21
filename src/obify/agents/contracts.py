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

    trace_metadata = dict(result.metadata)
    trace = {
        "agent_role": role,
        "agent_source": source,
        "agent_confidence": result.confidence,
        "agent_message_codes": tuple(message.code for message in result.messages if message.code),
    }
    if isinstance(trace_metadata.get("provider"), str):
        trace["agent_provider"] = trace_metadata["provider"]
    if isinstance(trace_metadata.get("model"), str):
        trace["agent_model"] = trace_metadata["model"]
    if isinstance(trace_metadata.get("usage"), dict):
        trace["agent_usage"] = trace_metadata["usage"]
    if isinstance(trace_metadata.get("model_usage"), dict):
        trace["agent_model_usage"] = trace_metadata["model_usage"]
    if trace_metadata.get("latency_sec") is not None:
        trace["agent_latency_sec"] = trace_metadata["latency_sec"]
    for source_key, trace_key in (
        ("agent_call_id", "agent_call_id"),
        ("agent_status", "agent_status"),
        ("provider_latency_sec", "agent_provider_latency_sec"),
        ("provider_duration_sec", "agent_provider_duration_sec"),
        ("provider_api_latency_sec", "agent_provider_api_latency_sec"),
        ("response_parse_sec", "agent_response_parse_sec"),
        ("response_mapping_sec", "agent_response_mapping_sec"),
        ("runtime_elapsed_sec", "agent_runtime_elapsed_sec"),
        ("runtime_timeout_sec", "agent_runtime_timeout_sec"),
        ("prompt_chars", "agent_prompt_chars"),
        ("instructions_chars", "agent_instructions_chars"),
        ("request_chars", "agent_request_chars"),
        ("response_chars", "agent_response_chars"),
        ("output_schema_chars", "agent_output_schema_chars"),
        ("cacheable_prompt_chars", "agent_cacheable_prompt_chars"),
        ("dynamic_prompt_chars", "agent_dynamic_prompt_chars"),
        ("provider_prompt_cache_enabled", "agent_prompt_cache_enabled"),
        ("provider_prompt_cache_ttl", "agent_prompt_cache_ttl"),
        ("provider_cache_creation_input_tokens", "agent_cache_creation_input_tokens"),
        ("provider_cache_read_input_tokens", "agent_cache_read_input_tokens"),
        ("provider_uncached_input_tokens", "agent_uncached_input_tokens"),
        ("provider_turn_count", "agent_provider_turn_count"),
        ("provider_stop_reason", "agent_provider_stop_reason"),
        ("provider_session_id", "agent_provider_session_id"),
        ("provider_request_id", "agent_provider_request_id"),
        ("creative_brief_fingerprint", "creative_brief_fingerprint"),
        (
            "creative_brief_applied_directive_ids",
            "creative_brief_applied_directive_ids",
        ),
        ("creative_brief_decision_summary", "creative_brief_decision_summary"),
    ):
        if trace_metadata.get(source_key) is not None:
            trace[trace_key] = trace_metadata[source_key]
    cost = trace_metadata.get("cost_usd")
    if cost is None:
        cost = trace_metadata.get("estimated_cost_usd")
    if cost is not None:
        trace["agent_estimated_cost_usd"] = cost
    for key in (
        "instruction_fingerprint",
        "instruction_override_applied",
        "instruction_requirement_count",
        "compliance_status",
        "compliance_score",
        "compliance_violations",
        "compliance_summary",
        "compliance_reviewer",
        "compliance_repair_attempted",
        "compliance_selected_candidate",
        "compliance_candidates",
    ):
        if key in trace_metadata:
            trace[key] = trace_metadata[key]
    return trace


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

    error_metadata = getattr(error, "metadata", None)
    metadata = {
        **result.metadata,
        **(error_metadata if isinstance(error_metadata, dict) else {}),
    }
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
        "metadata": metadata,
    }
