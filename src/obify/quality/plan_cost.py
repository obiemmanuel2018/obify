from __future__ import annotations

from dataclasses import asdict, is_dataclass
from typing import Any

from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState


PLAN_COST_KIND = "obify.v2.plan_cost_report"


def build_plan_cost_report(context: PipelineContext, state: PipelineState) -> dict[str, Any]:
    """Build a creator-facing cost/usage report for the planning checkpoint."""

    items: list[dict[str, Any]] = []
    _append_research_item(items, _metadata_from_value(state.research))
    _append_agent_item(items, "producer", "production_brief", _metadata_from_value(state.production_brief))
    _append_agent_item(items, "retention_director", "retention", _metadata_from_value(state.retention))
    _append_agent_item(items, "story_editor", "editorial", _metadata_from_value(state.editorial))
    _append_agent_item(items, "scene_writer", "script", _metadata_from_value(state.script))
    _append_artifact_items(items, state.artifacts)
    return _report(context, items, status="complete")


def build_plan_cost_report_from_artifacts(context: PipelineContext) -> dict[str, Any]:
    """Build a partial cost report from persisted plan artifacts after a failed run."""

    items: list[dict[str, Any]] = []
    for artifact_name, stage, role in (
        ("research-dossier", "research", None),
        ("production-brief", "production_brief", "producer"),
        ("retention-plan", "retention", "retention_director"),
        ("editorial-plan", "editorial", "story_editor"),
        ("script-plan", "script", "scene_writer"),
        ("script-quality", "script_quality", None),
        ("source-grounding", "source_grounding", None),
        ("evidence-binder", "evidence_binder", None),
    ):
        data = _read_plan_artifact(context, artifact_name)
        if not isinstance(data, dict):
            continue
        metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        if stage == "research":
            _append_research_item(items, metadata)
        elif role:
            _append_agent_item(items, role, stage, metadata)
        else:
            _append_deterministic_item(items, stage, metadata)
    return _report(context, items, status="partial")


def write_plan_cost_report(context: PipelineContext, report: dict[str, Any]) -> None:
    context.manifests.write_json(context.cache.plan_artifact("plan-cost"), report)


def _append_research_item(items: list[dict[str, Any]], metadata: dict[str, Any]) -> None:
    if not metadata:
        return
    cost = _numeric_cost(metadata.get("costs") or metadata.get("cost_usd") or metadata.get("estimated_cost_usd"))
    if cost is None and not _has_usage(metadata):
        return
    items.append(
        _cost_item(
            stage="research",
            role=None,
            provider=str(metadata.get("provider") or metadata.get("source") or "research"),
            model=_metadata_model(metadata),
            metadata=metadata,
            estimated_cost_usd=cost,
            cost_source="provider_reported" if cost is not None else "not_reported",
        )
    )


def _append_agent_item(items: list[dict[str, Any]], role: str, stage: str, metadata: dict[str, Any]) -> None:
    if not metadata:
        return
    source = str(metadata.get("source") or metadata.get("agent_source") or "")
    has_agent_trace = bool(metadata.get("agent_role") or metadata.get("agent_source") or "agent" in source)
    diagnostics = metadata.get("agent_diagnostics")
    if not has_agent_trace and not diagnostics:
        return

    usage = _usage_metadata(metadata)
    cost = _usage_cost(usage) or _numeric_cost(
        metadata.get("agent_estimated_cost_usd") or metadata.get("cost_usd") or metadata.get("estimated_cost_usd")
    )
    items.append(
        _cost_item(
            stage=stage,
            role=str(metadata.get("agent_role") or role),
            provider=_provider_from_metadata(metadata),
            model=_metadata_model(metadata),
            metadata=metadata,
            estimated_cost_usd=cost,
            cost_source="provider_reported" if cost is not None else "not_reported",
            usage=usage,
        )
    )
    _append_agent_diagnostic_items(items, stage, role, diagnostics)


def _append_agent_diagnostic_items(items: list[dict[str, Any]], stage: str, role: str, diagnostics: Any) -> None:
    if not isinstance(diagnostics, (list, tuple)):
        return
    for index, diagnostic in enumerate(diagnostics, start=1):
        if not isinstance(diagnostic, dict):
            continue
        metadata = diagnostic.get("metadata") if isinstance(diagnostic.get("metadata"), dict) else {}
        usage = _usage_metadata(metadata)
        cost = _usage_cost(usage) or _numeric_cost(
            metadata.get("agent_estimated_cost_usd") or metadata.get("cost_usd") or metadata.get("estimated_cost_usd")
        )
        if cost is None and not usage:
            continue
        items.append(
            _cost_item(
                stage=f"{stage}:diagnostic:{index}",
                role=str(diagnostic.get("role") or role),
                provider=_provider_from_metadata(metadata),
                model=_metadata_model(metadata),
                metadata=metadata,
                estimated_cost_usd=cost,
                cost_source="provider_reported" if cost is not None else "not_reported",
                usage=usage,
            )
        )


def _append_artifact_items(items: list[dict[str, Any]], artifacts: dict[str, Any]) -> None:
    for name, value in sorted(artifacts.items()):
        if name in {"plan_quality", "plan_cost"}:
            continue
        metadata = _metadata_from_value(value)
        if not metadata:
            continue
        if metadata.get("agent_role") or metadata.get("agent_source"):
            _append_agent_item(items, str(metadata.get("agent_role") or name), name, metadata)
        elif _has_usage(metadata) or _numeric_cost(metadata.get("cost_usd") or metadata.get("estimated_cost_usd")) is not None:
            _append_deterministic_item(items, name, metadata)


def _append_deterministic_item(items: list[dict[str, Any]], stage: str, metadata: dict[str, Any]) -> None:
    usage = _usage_metadata(metadata)
    cost = _usage_cost(usage) or _numeric_cost(metadata.get("cost_usd") or metadata.get("estimated_cost_usd"))
    if cost is None and not usage:
        return
    items.append(
        _cost_item(
            stage=stage,
            role=None,
            provider=_provider_from_metadata(metadata),
            model=_metadata_model(metadata),
            metadata=metadata,
            estimated_cost_usd=cost,
            cost_source="provider_reported" if cost is not None else "not_reported",
            usage=usage,
        )
    )


def _cost_item(
    *,
    stage: str,
    role: str | None,
    provider: str | None,
    model: str | None,
    metadata: dict[str, Any],
    estimated_cost_usd: float | None,
    cost_source: str,
    usage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    usage = usage or _usage_metadata(metadata)
    input_tokens, output_tokens, total_tokens = _token_counts(usage)
    item = {
        "call_id": metadata.get("agent_call_id"),
        "stage": stage,
        "role": role,
        "provider": provider,
        "model": model,
        "cached": _is_cached(metadata),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "estimated_cost_usd": _round_cost(estimated_cost_usd),
        "cost_source": cost_source,
    }
    return {key: value for key, value in item.items() if value is not None}


def _report(context: PipelineContext, items: list[dict[str, Any]], *, status: str) -> dict[str, Any]:
    items = _deduplicate_agent_calls(items)
    known_total = sum(float(item.get("estimated_cost_usd") or 0.0) for item in items)
    unknown_items = tuple(item for item in items if item.get("estimated_cost_usd") is None and not item.get("cached"))
    cached_items = tuple(item for item in items if item.get("cached") is True)
    token_items = tuple(item for item in items if item.get("total_tokens") is not None)
    notes = [
        "Costs are USD estimates based on provider-reported usage when available.",
        "Items without provider usage are listed as unknown instead of guessed.",
    ]
    if unknown_items:
        notes.append("Some direct model API calls did not report token usage.")
    if cached_items:
        notes.append("Cached stages are listed for traceability and should not add new provider cost.")
    return {
        "kind": PLAN_COST_KIND,
        "status": status,
        "episode_id": context.episode_id,
        "currency": "USD",
        "known_cost_usd": _round_cost(known_total),
        "total_estimated_cost_usd": _round_cost(known_total),
        "coverage": "partial" if unknown_items else "known",
        "unknown_cost_item_count": len(unknown_items),
        "cached_item_count": len(cached_items),
        "token_usage_item_count": len(token_items),
        "item_count": len(items),
        "items": items,
        "summary": _summary(known_total, unknown_items),
        "notes": notes,
    }


def _deduplicate_agent_calls(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    unique: list[dict[str, Any]] = []
    seen_call_ids: set[str] = set()
    for item in items:
        call_id = item.get("call_id")
        if not isinstance(call_id, str) or not call_id.strip():
            unique.append(item)
            continue
        normalized = call_id.strip()
        if normalized in seen_call_ids:
            continue
        seen_call_ids.add(normalized)
        unique.append(item)
    return unique


def _summary(known_total: float, unknown_items: tuple[dict[str, Any], ...]) -> str:
    amount = f"${known_total:.4f}"
    if unknown_items:
        return f"Known plan cost is {amount}; {len(unknown_items)} item(s) did not report token usage."
    return f"Estimated plan cost is {amount}."


def _metadata_from_value(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        metadata = value.get("metadata")
        return dict(metadata) if isinstance(metadata, dict) else dict(value)
    metadata = getattr(value, "metadata", None)
    if isinstance(metadata, dict):
        return dict(metadata)
    if is_dataclass(value):
        data = asdict(value)
        metadata = data.get("metadata")
        return dict(metadata) if isinstance(metadata, dict) else {}
    return {}


def _usage_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    for key in ("usage", "token_usage", "agent_usage", "model_usage"):
        value = metadata.get(key)
        if isinstance(value, dict):
            return dict(value)
    return {}


def _has_usage(metadata: dict[str, Any]) -> bool:
    return bool(_usage_metadata(metadata))


def _usage_cost(usage: dict[str, Any]) -> float | None:
    for key in ("cost_usd", "total_cost_usd", "estimated_cost_usd", "cost"):
        cost = _numeric_cost(usage.get(key))
        if cost is not None:
            return cost
    return None


def _token_counts(usage: dict[str, Any]) -> tuple[int | None, int | None, int | None]:
    input_tokens = _int_or_none(
        usage.get("input_tokens")
        or usage.get("prompt_tokens")
        or usage.get("input")
        or usage.get("prompt")
    )
    output_tokens = _int_or_none(
        usage.get("output_tokens")
        or usage.get("completion_tokens")
        or usage.get("output")
        or usage.get("completion")
    )
    total_tokens = _int_or_none(usage.get("total_tokens") or usage.get("total"))
    if total_tokens is None and (input_tokens is not None or output_tokens is not None):
        total_tokens = int(input_tokens or 0) + int(output_tokens or 0)
    return input_tokens, output_tokens, total_tokens


def _provider_from_metadata(metadata: dict[str, Any]) -> str | None:
    provider = metadata.get("provider") or metadata.get("agent_provider") or metadata.get("source")
    if isinstance(provider, str) and provider.strip():
        return provider.strip()
    return None


def _metadata_model(metadata: dict[str, Any]) -> str | None:
    model = metadata.get("model") or metadata.get("agent_model") or metadata.get("research_model")
    if isinstance(model, str) and model.strip():
        return model.strip()
    return None


def _is_cached(metadata: dict[str, Any]) -> bool:
    cache = metadata.get("stage_cache")
    return isinstance(cache, dict) and cache.get("reused") is True


def _numeric_cost(value: Any) -> float | None:
    if isinstance(value, bool) or value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip().replace("$", "")
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            return None
    return None


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _round_cost(value: float | None) -> float | None:
    if value is None:
        return None
    return round(float(value), 6)


def _read_plan_artifact(context: PipelineContext, name: str) -> dict[str, Any] | None:
    path = context.cache.plan_artifact(name)
    if not path.exists():
        return None
    try:
        data = context.manifests.read_json(path)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None
