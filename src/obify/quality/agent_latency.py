from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import fields, is_dataclass
from typing import Any

from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState


def build_agent_latency_report(context: PipelineContext, state: PipelineState) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    seen_call_ids: set[str] = set()
    seen_objects: set[int] = set()
    sources = (
        ("planning_bundle", state.artifacts.get("planning_bundle")),
        ("production_brief", state.production_brief),
        ("retention", state.retention),
        ("editorial", state.editorial),
        ("script", state.script),
        ("voiceover_direction", state.voiceover_chunks),
        ("visual", state.assets),
        ("sound", state.assets),
        ("review", state.review),
        ("artifacts", state.artifacts),
    )
    for stage_name, value in sources:
        for location, metadata in _metadata_candidates(value, stage_name, seen_objects):
            _append_metadata_item(items, location, metadata, seen_call_ids)

    latencies = [float(item["latency_sec"]) for item in items]
    total = round(sum(latencies), 3)
    slowest = max(items, key=lambda item: float(item["latency_sec"]), default=None)
    input_tokens = sum(int(item.get("input_tokens") or 0) for item in items)
    output_tokens = sum(int(item.get("output_tokens") or 0) for item in items)
    known_cost = sum(float(item.get("estimated_cost_usd") or 0.0) for item in items)
    failed_calls = sum(item.get("status") in {"failed", "timed_out"} for item in items)
    return {
        "kind": "obify.v2.agent_latency_report",
        "schema_version": 2,
        "episode_id": context.episode_id,
        "agent_call_count": len(items),
        "successful_call_count": len(items) - failed_calls,
        "failed_call_count": failed_calls,
        "usage_reported_call_count": sum("total_tokens" in item for item in items),
        "cost_reported_call_count": sum("estimated_cost_usd" in item for item in items),
        "prompt_size_reported_call_count": sum("request_chars" in item for item in items),
        "total_agent_latency_sec": total,
        "total_provider_latency_sec": _sum_field(items, "provider_latency_sec"),
        "total_provider_api_latency_sec": _sum_field(items, "provider_api_latency_sec"),
        "p50_agent_latency_sec": _percentile(latencies, 50),
        "p95_agent_latency_sec": _percentile(latencies, 95),
        "total_input_tokens": input_tokens,
        "total_output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "known_cost_usd": round(known_cost, 6),
        "slowest_agent": slowest,
        "items": items,
        "summary": _summary(total, slowest, failed_calls),
    }


def write_agent_latency_report(context: PipelineContext, report: dict[str, Any]) -> None:
    context.manifests.write_json(context.cache.plan_artifact("agent-latency"), report)


def _append_metadata_item(
    items: list[dict[str, Any]],
    stage_name: str,
    metadata: dict[str, Any],
    seen_call_ids: set[str],
) -> None:
    latency = _number_from(metadata, "agent_latency_sec", "latency_sec", "runtime_elapsed_sec")
    if latency is None:
        return
    call_id = _text_from(metadata, "agent_call_id")
    if call_id and call_id in seen_call_ids:
        return
    if call_id:
        seen_call_ids.add(call_id)

    usage = _dict_from(metadata, "agent_usage", "usage", "token_usage")
    input_tokens = _int_from(usage, "input_tokens", "prompt_tokens", "input", "prompt")
    output_tokens = _int_from(
        usage, "output_tokens", "completion_tokens", "output", "completion"
    )
    total_tokens = _int_from(usage, "total_tokens", "total")
    if total_tokens is None and (input_tokens is not None or output_tokens is not None):
        total_tokens = int(input_tokens or 0) + int(output_tokens or 0)

    item = {
        "call_id": call_id,
        "stage": stage_name,
        "role": _value_from(metadata, "agent_role", "role"),
        "source": _value_from(metadata, "agent_source", "source"),
        "provider": _value_from(metadata, "agent_provider", "provider"),
        "model": _value_from(metadata, "agent_model", "model"),
        "status": _value_from(metadata, "agent_status", "status"),
        "latency_sec": round(latency, 3),
        "provider_latency_sec": _rounded_from(
            metadata, "agent_provider_latency_sec", "provider_latency_sec"
        ),
        "provider_duration_sec": _rounded_from(
            metadata, "agent_provider_duration_sec", "provider_duration_sec"
        ),
        "provider_api_latency_sec": _rounded_from(
            metadata, "agent_provider_api_latency_sec", "provider_api_latency_sec"
        ),
        "response_parse_sec": _rounded_from(
            metadata, "agent_response_parse_sec", "response_parse_sec"
        ),
        "runtime_elapsed_sec": _rounded_from(
            metadata, "agent_runtime_elapsed_sec", "runtime_elapsed_sec"
        ),
        "request_chars": _int_from(metadata, "agent_request_chars", "request_chars"),
        "response_chars": _int_from(metadata, "agent_response_chars", "response_chars"),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "estimated_cost_usd": _number_from(
            metadata, "agent_estimated_cost_usd", "cost_usd", "estimated_cost_usd"
        ),
        "provider_turn_count": _int_from(
            metadata, "agent_provider_turn_count", "provider_turn_count"
        ),
        "provider_stop_reason": _value_from(
            metadata, "agent_provider_stop_reason", "provider_stop_reason"
        ),
    }
    items.append({key: value for key, value in item.items() if value is not None})


def _metadata_candidates(
    value: Any,
    location: str,
    seen_objects: set[int] | None = None,
):
    seen_objects = seen_objects if seen_objects is not None else set()
    if value is None or isinstance(value, (str, bytes, int, float, bool)):
        return
    identity = id(value)
    if identity in seen_objects:
        return
    seen_objects.add(identity)

    if isinstance(value, Mapping):
        if _looks_like_agent_metadata(value):
            yield location, dict(value)
        for key, child in value.items():
            yield from _metadata_candidates(child, f"{location}.{key}", seen_objects)
        return
    if is_dataclass(value) and not isinstance(value, type):
        for field in fields(value):
            yield from _metadata_candidates(
                getattr(value, field.name), f"{location}.{field.name}", seen_objects
            )
        return
    if isinstance(value, Sequence):
        for index, child in enumerate(value):
            yield from _metadata_candidates(child, f"{location}[{index}]", seen_objects)


def _looks_like_agent_metadata(value: Mapping[str, Any]) -> bool:
    has_latency = any(
        isinstance(value.get(key), (int, float)) and not isinstance(value.get(key), bool)
        for key in ("agent_latency_sec", "latency_sec", "runtime_elapsed_sec")
    )
    has_identity = any(
        value.get(key) is not None
        for key in (
            "agent_call_id",
            "agent_role",
            "role",
            "agent_provider",
            "provider",
            "agent_source",
            "source",
            "agent_status",
        )
    )
    return has_latency and has_identity


def _dict_from(metadata: Mapping[str, Any], *keys: str) -> dict[str, Any]:
    value = _value_from(metadata, *keys)
    return dict(value) if isinstance(value, Mapping) else {}


def _value_from(metadata: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if metadata.get(key) is not None:
            return metadata[key]
    return None


def _text_from(metadata: Mapping[str, Any], *keys: str) -> str | None:
    value = _value_from(metadata, *keys)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _number_from(metadata: Mapping[str, Any], *keys: str) -> float | None:
    value = _value_from(metadata, *keys)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _rounded_from(metadata: Mapping[str, Any], *keys: str) -> float | None:
    value = _number_from(metadata, *keys)
    return round(value, 3) if value is not None else None


def _int_from(metadata: Mapping[str, Any], *keys: str) -> int | None:
    value = _value_from(metadata, *keys)
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _sum_field(items: list[dict[str, Any]], key: str) -> float:
    return round(sum(float(item.get(key) or 0.0) for item in items), 3)


def _percentile(values: list[float], percentile: int) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * (percentile / 100.0)
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = index - lower
    return round(ordered[lower] + (ordered[upper] - ordered[lower]) * fraction, 3)


def _summary(total: float, slowest: dict[str, Any] | None, failed_calls: int) -> str:
    if slowest is None:
        return "No model-backed agent latency was reported."
    role = slowest.get("role") or slowest.get("stage")
    failures = f"; {failed_calls} failed or timed out" if failed_calls else ""
    return (
        f"Model-backed agents reported {total:.1f}s total latency{failures}; "
        f"slowest was {role} at {slowest['latency_sec']:.1f}s."
    )
