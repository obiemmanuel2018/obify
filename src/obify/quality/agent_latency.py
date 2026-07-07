from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any

from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState


def build_agent_latency_report(context: PipelineContext, state: PipelineState) -> dict[str, Any]:
    items: list[dict[str, Any]] = []
    for stage_name, value in (
        ("planning_bundle", state.artifacts.get("planning_bundle")),
        ("production_brief", state.production_brief),
        ("retention", state.retention),
        ("editorial", state.editorial),
        ("script", state.script),
        ("voiceover_direction", state.voiceover_chunks),
        ("visual", state.assets),
        ("sound", state.assets),
        ("review", state.review),
    ):
        _append_metadata_item(items, stage_name, _metadata(value))
    total = round(sum(float(item["latency_sec"]) for item in items), 3)
    slowest = max(items, key=lambda item: float(item["latency_sec"]), default=None)
    return {
        "kind": "obify.v2.agent_latency_report",
        "episode_id": context.episode_id,
        "agent_call_count": len(items),
        "total_agent_latency_sec": total,
        "slowest_agent": slowest,
        "items": items,
        "summary": _summary(total, slowest),
    }


def write_agent_latency_report(context: PipelineContext, report: dict[str, Any]) -> None:
    context.manifests.write_json(context.cache.plan_artifact("agent-latency"), report)


def _append_metadata_item(items: list[dict[str, Any]], stage_name: str, metadata: dict[str, Any]) -> None:
    latency = metadata.get("agent_latency_sec")
    if not isinstance(latency, (int, float)):
        return
    items.append(
        {
            "stage": stage_name,
            "role": metadata.get("agent_role") or metadata.get("role"),
            "source": metadata.get("agent_source") or metadata.get("source"),
            "provider": metadata.get("agent_provider") or metadata.get("provider"),
            "model": metadata.get("agent_model") or metadata.get("model"),
            "latency_sec": round(float(latency), 3),
        }
    )


def _metadata(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        metadata = value.get("metadata") if isinstance(value.get("metadata"), dict) else value
        return dict(metadata)
    metadata = getattr(value, "metadata", None)
    if isinstance(metadata, dict):
        return dict(metadata)
    if is_dataclass(value):
        data = asdict(value)
        metadata = data.get("metadata")
        if isinstance(metadata, dict):
            return dict(metadata)
    return {}


def _summary(total: float, slowest: dict[str, Any] | None) -> str:
    if slowest is None:
        return "No model-backed agent latency was reported."
    role = slowest.get("role") or slowest.get("stage")
    return f"Model-backed agents reported {total:.1f}s total latency; slowest was {role} at {slowest['latency_sec']:.1f}s."
