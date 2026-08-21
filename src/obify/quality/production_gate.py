from __future__ import annotations

from typing import Any, Mapping

from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.quality.evidence_binder import build_evidence_binder_report
from obify.quality.opportunity_release import build_opportunity_release_report
from obify.quality.packaging_promise import build_packaging_to_promise_report
from obify.quality.plan_cost import build_plan_cost_report
from obify.quality.production_cost import (
    FORECAST_ARTIFACT,
    FORECAST_PLAN,
    build_production_cost_forecast,
)
from obify.quality.source_grounding import build_source_grounding_report


GATE_ARTIFACT = "production_gate"
GATE_PLAN = "production-gate"


class ProductionGateError(RuntimeError):
    """Raised when automated readiness checks block production."""


def build_production_gate(
    context: PipelineContext,
    state: PipelineState,
) -> dict[str, Any]:
    """Build the deterministic gate that authorizes automated production."""

    plan_quality = _artifact_mapping(state, "plan_quality")
    evidence = _artifact_mapping(state, "evidence_binder") or build_evidence_binder_report(state)
    grounding = build_source_grounding_report(state)
    packaging = (
        _artifact_mapping(state, "packaging_to_promise_validation")
        or build_packaging_to_promise_report(state)
    )
    release = (
        _artifact_mapping(state, "opportunity_release_gate")
        or build_opportunity_release_report(state)
    )
    plan_cost = _artifact_mapping(state, "plan_cost") or build_plan_cost_report(context, state)
    forecast = build_production_cost_forecast(context, state, plan_cost=plan_cost)

    release_required = bool(release.get("required"))
    checks = (
        _check(
            "script_present",
            state.script is not None and bool(state.script.segments),
            True,
            "A non-empty script is available.",
        ),
        _check(
            "plan_quality",
            plan_quality.get("status") in {"approved", "revise"},
            True,
            f"status={plan_quality.get('status', 'missing')}",
        ),
        _check(
            "source_grounding",
            bool(grounding.get("ready")),
            bool(grounding.get("required")),
            f"status={grounding.get('status', 'missing')}",
        ),
        _check(
            "evidence_binder",
            bool(evidence.get("ready")),
            bool(evidence.get("required")),
            f"status={evidence.get('status', 'missing')}",
        ),
        _check(
            "publish_package",
            state.publish_package is not None,
            True,
            "Final planning package is available.",
        ),
        _check(
            "packaging_to_promise",
            bool(packaging.get("ready")),
            release_required,
            f"status={packaging.get('status', 'not_applicable')}",
        ),
        _check(
            "opportunity_release",
            bool(release.get("ready")),
            release_required,
            f"status={release.get('status', 'not_applicable')}",
        ),
    )
    blockers = tuple(check for check in checks if check["required"] and not check["passed"])
    return {
        "kind": "obify.v2.production_gate",
        "schema_version": 1,
        "status": "ready" if not blockers else "blocked",
        "ready": not blockers,
        "check_count": len(checks),
        "blocking_check_count": len(blockers),
        "checks": checks,
        "cost": {
            "known_planning_cost_usd": plan_cost.get("known_cost_usd", 0.0),
            "estimated_remaining_cost_usd": forecast.get("estimated_remaining_cost_usd"),
            "estimated_total_upper_usd": forecast.get("estimated_total_upper_usd"),
            "forecast": forecast,
        },
        "next_action": (
            f"Run obify prepare {context.project.root}."
            if not blockers
            else f"Resolve failed checks in cache/plans/{GATE_PLAN}.json, then rerun obify plan {context.project.root}."
        ),
    }


def write_production_gate(
    context: PipelineContext,
    state: PipelineState,
) -> PipelineState:
    """Persist a fresh gate and its advisory cost forecast."""

    gate = build_production_gate(context, state)
    forecast = gate["cost"]["forecast"]
    context.manifests.write_json(context.cache.plan_artifact(FORECAST_PLAN), forecast)
    context.manifests.write_json(context.cache.plan_artifact(GATE_PLAN), gate)
    return state.with_artifact(FORECAST_ARTIFACT, forecast).with_artifact(GATE_ARTIFACT, gate)


def require_production_gate(
    context: PipelineContext,
    state: PipelineState,
) -> PipelineState:
    """Stop automatic production when deterministic checks are not ready."""

    gate = state.artifacts.get(GATE_ARTIFACT)
    if not isinstance(gate, Mapping):
        raise ProductionGateError("The automatic production gate has not been built.")
    if gate.get("ready") is True:
        return state
    checks = gate.get("checks")
    failed = (
        tuple(
            str(item.get("id"))
            for item in checks
            if isinstance(item, Mapping) and item.get("required") and not item.get("passed")
        )
        if isinstance(checks, (list, tuple))
        else ()
    )
    detail = ", ".join(failed) or "unknown readiness failure"
    raise ProductionGateError(
        f"Automatic production gate blocked: {detail}. "
        f"Inspect {context.cache.plan_artifact(GATE_PLAN)}."
    )


def _check(check_id: str, passed: bool, required: bool, detail: str) -> dict[str, Any]:
    return {
        "id": check_id,
        "required": required,
        "passed": passed,
        "status": "passed" if passed else "failed" if required else "advisory",
        "detail": detail,
    }


def _artifact_mapping(state: PipelineState, name: str) -> dict[str, Any]:
    value = state.artifacts.get(name)
    return dict(value) if isinstance(value, Mapping) else {}