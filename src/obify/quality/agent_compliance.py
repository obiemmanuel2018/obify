from __future__ import annotations

from dataclasses import fields, is_dataclass
from typing import Any

from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState


def build_agent_compliance_report(state: PipelineState) -> dict[str, Any]:
    """Collect non-blocking instruction-compliance traces from pipeline state."""

    entries: list[dict[str, Any]] = []
    _collect(state, entries, path="state")
    unique: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for item in entries:
        key = (
            item.get("agent_call_id"),
            item.get("agent_role"),
            item.get("instruction_fingerprint"),
            item.get("compliance_selected_candidate"),
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    risks = tuple(
        item for item in unique if item.get("compliance_status") != "instruction_compliant"
    )
    alignment_problems = tuple(
        item
        for item in unique
        if any(
            isinstance(violation, dict)
            and str(violation.get("requirement_id") or "").startswith("BRIEF-")
            for violation in item.get("compliance_violations", ())
        )
    )
    return {
        "kind": "obify.v2.agent_compliance",
        "status": "advisory" if risks else "compliant",
        "audited_call_count": len(unique),
        "instruction_compliant_count": len(unique) - len(risks),
        "accepted_with_instruction_risk_count": len(risks),
        "brief_aligned_count": len(unique) - len(alignment_problems),
        "brief_alignment_problem_count": len(alignment_problems),
        "brief_repair_attempt_count": sum(
            item.get("compliance_repair_attempted") is True for item in unique
        ),
        "non_blocking": True,
        "entries": tuple(unique),
        "unresolved_risks": risks,
        "unresolved_alignment_problems": alignment_problems,
    }


def write_agent_compliance_report(
    context: PipelineContext, report: dict[str, Any]
) -> None:
    context.manifests.write_json(
        context.cache.plan_artifact("agent-compliance"), report
    )


def _collect(value: Any, entries: list[dict[str, Any]], *, path: str) -> None:
    if isinstance(value, dict):
        if "compliance_status" in value:
            entries.append(
                {
                    "path": path,
                    **{
                        key: value[key]
                        for key in (
                            "agent_call_id",
                            "agent_role",
                            "agent_source",
                            "agent_provider",
                            "agent_model",
                            "agent_latency_sec",
                            "agent_estimated_cost_usd",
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
                            "creative_brief_fingerprint",
                            "creative_brief_applied_directive_ids",
                            "creative_brief_decision_summary",
                        )
                        if key in value
                    },
                }
            )
        for key, item in value.items():
            _collect(item, entries, path=f"{path}.{key}")
        return
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _collect(item, entries, path=f"{path}[{index}]")
        return
    if is_dataclass(value):
        for field in fields(value):
            _collect(getattr(value, field.name), entries, path=f"{path}.{field.name}")
