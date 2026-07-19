from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from typing import Any, Literal, Mapping

from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.pipeline.strategy_handoff import episode_strategy_from_state
from obify.quality.evidence_binder import build_evidence_binder_report
from obify.quality.opportunity_release import build_opportunity_release_report
from obify.quality.packaging_promise import build_packaging_to_promise_report
from obify.quality.plan_cost import build_plan_cost_report
from obify.quality.production_cost import (
    FORECAST_ARTIFACT,
    FORECAST_PLAN,
    build_production_cost_forecast,
    production_budget_block_reason,
)
from obify.quality.source_grounding import build_source_grounding_report


PreProductionDecision = Literal["approved", "revision_requested"]

CHECKPOINT_ARTIFACT = "preproduction_checkpoint"
DECISION_ARTIFACT = "preproduction_approval"
CHECKPOINT_PLAN = "preproduction-checkpoint"
DECISION_PLAN = "preproduction-approval"


class PreProductionApprovalError(RuntimeError):
    """Raised when a required creator decision cannot authorize production."""


def build_preproduction_checkpoint(
    context: PipelineContext,
    state: PipelineState,
) -> dict[str, Any]:
    """Build one creator-readable decision contract before paid production."""

    plan_quality = _artifact_mapping(state, "plan_quality")
    evidence_binder = _artifact_mapping(state, "evidence_binder") or build_evidence_binder_report(state)
    source_grounding = build_source_grounding_report(state)
    packaging = _artifact_mapping(state, "packaging_to_promise_validation") or build_packaging_to_promise_report(state)
    release = _artifact_mapping(state, "opportunity_release_gate") or build_opportunity_release_report(state)
    plan_cost = _artifact_mapping(state, "plan_cost") or build_plan_cost_report(context, state)
    production_forecast = build_production_cost_forecast(
        context,
        state,
        plan_cost=plan_cost,
    )
    approval_required = preproduction_approval_required(context, state)
    opportunity = _opportunity_summary(state)
    script = _script_summary(state)
    evidence = _evidence_summary(state, evidence_binder, source_grounding)
    packaging_summary = _packaging_summary(state)
    cost = _cost_summary(plan_cost, production_forecast)
    checks = _checks(
        state,
        plan_quality=plan_quality,
        evidence_binder=evidence_binder,
        source_grounding=source_grounding,
        packaging=packaging,
        release=release,
        production_forecast=production_forecast,
    )
    blockers = tuple(item for item in checks if item["required"] and not item["passed"])
    ready = not blockers
    limitations = _limitations(
        state,
        source_grounding=source_grounding,
        plan_cost=plan_cost,
        cost=cost,
    )
    fingerprint = _fingerprint(
        {
            "episode_id": context.episode_id,
            "opportunity": opportunity,
            "script": script,
            "evidence": evidence,
            "packaging": packaging_summary,
            "cost": cost,
            "checks": checks,
            "approval_required": approval_required,
        }
    )
    decision = _artifact_mapping(state, DECISION_ARTIFACT)
    approval_status = _approval_status(
        decision,
        fingerprint=fingerprint,
        ready=ready,
        required=approval_required,
    )
    status = (
        "blocked"
        if not ready
        else "approved"
        if approval_status == "approved"
        else "ready_for_approval"
        if approval_required
        else "ready"
    )
    return {
        "kind": "obify.v2.preproduction_checkpoint",
        "schema_version": 1,
        "status": status,
        "ready": ready,
        "approval_required": approval_required,
        "approval_status": approval_status,
        "episode_id": context.episode_id,
        "title": state.episode.title if state.episode is not None else context.episode_id,
        "fingerprint": fingerprint,
        "opportunity": opportunity,
        "script": script,
        "evidence": evidence,
        "packaging": packaging_summary,
        "cost": cost,
        "check_count": len(checks),
        "blocking_check_count": len(blockers),
        "checks": checks,
        "limitations": limitations,
        "decision": decision or None,
        "next_action": _next_action(
            context,
            ready=ready,
            required=approval_required,
            approval_status=approval_status,
        ),
    }


def preproduction_approval_required(
    context: PipelineContext,
    state: PipelineState,
) -> bool:
    """Return whether this episode needs explicit approval before production."""

    raw = _preproduction_settings(context.settings).get("required", "auto")
    if isinstance(raw, bool):
        return raw
    normalized = str(raw or "auto").strip().lower()
    if normalized in {"true", "yes", "on", "always", "required"}:
        return True
    if normalized in {"false", "no", "off", "never", "disabled"}:
        return False
    return episode_strategy_from_state(state) is not None or bool(
        build_opportunity_release_report(state).get("required")
    )


def apply_preproduction_decision(
    context: PipelineContext,
    state: PipelineState,
    *,
    decision: PreProductionDecision,
    note: str,
    reviewer: str | None = None,
) -> PipelineState:
    """Persist a fingerprint-bound creator decision in pipeline artifacts."""

    if decision not in {"approved", "revision_requested"}:
        raise ValueError(f"Unsupported pre-production decision: {decision!r}.")
    cleaned_note = " ".join(str(note or "").split()).strip()
    if not cleaned_note:
        raise ValueError("A pre-production decision note is required.")
    checkpoint = build_preproduction_checkpoint(context, state)
    if decision == "approved" and not checkpoint["ready"]:
        raise PreProductionApprovalError(
            "Pre-production cannot be approved while checkpoint checks are blocked."
        )
    record = {
        "kind": "obify.v2.preproduction_approval",
        "schema_version": 1,
        "decision": decision,
        "approved": decision == "approved",
        "checkpoint_fingerprint": checkpoint["fingerprint"],
        "reviewer": " ".join(str(reviewer or "creator").split()).strip() or "creator",
        "note": cleaned_note,
        "decided_at": datetime.now(timezone.utc).isoformat(),
    }
    updated = state.with_artifact(DECISION_ARTIFACT, record)
    refreshed = build_preproduction_checkpoint(context, updated)
    forecast = refreshed["cost"]["forecast"]
    updated = updated.with_artifact(FORECAST_ARTIFACT, forecast)
    context.manifests.write_json(context.cache.plan_artifact(FORECAST_PLAN), forecast)
    context.manifests.write_json(context.cache.plan_artifact(DECISION_PLAN), record)
    context.manifests.write_json(context.cache.plan_artifact(CHECKPOINT_PLAN), refreshed)
    return updated.with_artifact(CHECKPOINT_ARTIFACT, refreshed)


def require_preproduction_approval(
    context: PipelineContext,
    state: PipelineState,
) -> PipelineState:
    """Validate a required decision and return state with a fresh checkpoint."""

    checkpoint = build_preproduction_checkpoint(context, state)
    context.manifests.write_json(context.cache.plan_artifact(CHECKPOINT_PLAN), checkpoint)
    forecast = checkpoint["cost"]["forecast"]
    context.manifests.write_json(context.cache.plan_artifact(FORECAST_PLAN), forecast)
    updated = (
        state.with_artifact(FORECAST_ARTIFACT, forecast)
        .with_artifact(CHECKPOINT_ARTIFACT, checkpoint)
    )
    budget_reason = production_budget_block_reason(forecast)
    if budget_reason:
        raise PreProductionApprovalError(f"Production budget blocked: {budget_reason}")
    if not checkpoint["approval_required"]:
        return updated
    if not checkpoint["ready"]:
        raise PreProductionApprovalError(
            "Pre-production checkpoint is blocked. Resolve its failed checks before approval."
        )
    status = checkpoint["approval_status"]
    if status == "approved":
        return updated
    if status == "stale":
        reason = "The existing approval is stale because the plan, evidence, packaging, or cost basis changed."
    elif status == "revision_requested":
        reason = "The creator requested revisions and has not approved the updated plan."
    else:
        reason = "Creator pre-production approval has not been recorded."
    raise PreProductionApprovalError(
        f"{reason} Run `obify preproduction summary {context.project.root}` and approve before continuing."
    )


def _checks(
    state: PipelineState,
    *,
    plan_quality: Mapping[str, Any],
    evidence_binder: Mapping[str, Any],
    source_grounding: Mapping[str, Any],
    packaging: Mapping[str, Any],
    release: Mapping[str, Any],
    production_forecast: Mapping[str, Any],
) -> tuple[dict[str, Any], ...]:
    release_required = bool(release.get("required"))
    return (
        _check("script_present", state.script is not None and bool(state.script.segments), True, "A non-empty script is available."),
        _check("plan_quality", plan_quality.get("status") == "approved", True, f"status={plan_quality.get('status', 'missing')}"),
        _check("source_grounding", bool(source_grounding.get("ready")), bool(source_grounding.get("required")), f"status={source_grounding.get('status', 'missing')}"),
        _check("evidence_binder", bool(evidence_binder.get("ready")), bool(evidence_binder.get("required")), f"status={evidence_binder.get('status', 'missing')}"),
        _check("publish_package", state.publish_package is not None, True, "Final planning package is available."),
        _check("packaging_to_promise", bool(packaging.get("ready")), release_required, f"status={packaging.get('status', 'not_applicable')}"),
        _check("opportunity_release", bool(release.get("ready")), release_required, f"status={release.get('status', 'not_applicable')} score={release.get('score', 1.0)}"),
        _check(
            "production_budget",
            production_budget_block_reason(production_forecast) is None,
            _forecast_has_hard_limit(production_forecast),
            f"status={production_forecast.get('status', 'missing')} budget={_forecast_budget_status(production_forecast)}",
        ),
    )


def _check(check_id: str, passed: bool, required: bool, detail: str) -> dict[str, Any]:
    return {
        "id": check_id,
        "required": required,
        "passed": passed,
        "status": "passed" if passed else "failed" if required else "advisory",
        "detail": detail,
    }


def _opportunity_summary(state: PipelineState) -> dict[str, Any]:
    strategy = episode_strategy_from_state(state)
    if strategy is None:
        return {"selected": False}
    return {
        "selected": True,
        "opportunity_id": strategy.opportunity_id,
        "topic": strategy.topic,
        "angle": strategy.angle,
        "target_viewer": strategy.target_viewer,
        "viewer_promise": strategy.viewer_promise,
        "click_trigger": strategy.click_trigger,
        "payoff": strategy.payoff,
        "opening_contract": strategy.opening_contract,
    }


def _script_summary(state: PipelineState) -> dict[str, Any]:
    if state.script is None:
        return {"present": False, "segment_count": 0, "duration_sec": 0.0}
    duration = sum(float(segment.estimated_duration_sec or 0.0) for segment in state.script.segments)
    return {
        "present": True,
        "title": state.script.title,
        "synopsis": state.script.synopsis,
        "segment_count": len(state.script.segments),
        "duration_sec": round(duration, 2),
        "opening_preview": _preview(state.script.segments[0].text) if state.script.segments else "",
        "closing_preview": _preview(state.script.segments[-1].text) if state.script.segments else "",
    }


def _evidence_summary(
    state: PipelineState,
    binder: Mapping[str, Any],
    grounding: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "required": bool(grounding.get("required")),
        "source_grounding_status": grounding.get("status"),
        "source_count": len(state.research.sources) if state.research is not None else 0,
        "claim_count": len(state.research.claims) if state.research is not None else 0,
        "bound_segment_count": int(binder.get("bound_segment_count") or 0),
        "unbound_factual_count": int(binder.get("unbound_factual_count") or 0),
        "requirement_coverage_status": binder.get("selected_requirement_coverage_status"),
        "internal_advisory_count": int(grounding.get("internal_advisory_issue_count") or 0),
        "creator_action_issue_count": int(grounding.get("creator_action_issue_count") or 0),
    }


def _packaging_summary(state: PipelineState) -> dict[str, Any]:
    package = state.publish_package
    if package is None:
        return {"present": False, "thumbnail_concepts": ()}
    return {
        "present": True,
        "title": package.title,
        "description_preview": _preview(package.description, limit=260),
        "thumbnail_concepts": tuple(
            {
                "overlay_text": item.overlay_text,
                "visual_direction": item.visual_direction,
                "rationale": item.rationale,
            }
            for item in package.thumbnail_concepts
        ),
        "tag_count": len(package.tags),
        "chapter_count": len(package.chapters),
    }


def _cost_summary(
    plan_cost: Mapping[str, Any],
    production_forecast: Mapping[str, Any],
) -> dict[str, Any]:
    planning = _float_or_none(plan_cost.get("known_cost_usd")) or 0.0
    remaining = _float_or_none(production_forecast.get("estimated_remaining_cost_usd"))
    return {
        "currency": "USD",
        "known_planning_cost_usd": round(planning, 6),
        "planning_cost_coverage": plan_cost.get("coverage", "missing"),
        "unknown_planning_cost_item_count": int(plan_cost.get("unknown_cost_item_count") or 0),
        "estimated_remaining_cost_usd": round(remaining, 6) if remaining is not None else None,
        "estimated_remaining_upper_usd": production_forecast.get("estimated_remaining_upper_usd"),
        "estimated_total_cost_usd": production_forecast.get("estimated_total_cost_usd"),
        "estimated_total_upper_usd": production_forecast.get("estimated_total_upper_usd"),
        "remaining_estimate_source": production_forecast.get("estimate_source", "not_configured"),
        "forecast_status": production_forecast.get("status", "missing"),
        "forecast": dict(production_forecast),
    }

def _limitations(
    state: PipelineState,
    *,
    source_grounding: Mapping[str, Any],
    plan_cost: Mapping[str, Any],
    cost: Mapping[str, Any],
) -> tuple[dict[str, str], ...]:
    items: list[dict[str, str]] = []
    if int(plan_cost.get("unknown_cost_item_count") or 0):
        items.append({"code": "partial_planning_cost", "message": "Some planning calls did not report provider usage."})
    forecast = cost.get("forecast") if isinstance(cost.get("forecast"), Mapping) else {}
    if forecast.get("coverage") == "partial":
        items.append(
            {
                "code": "remaining_cost_partial",
                "message": "One or more enabled production components do not have matching creator-configured prices.",
            }
        )
    internal = int(source_grounding.get("internal_advisory_issue_count") or 0)
    if internal:
        items.append({"code": "internal_evidence_advisories", "message": f"{internal} internal evidence alignment advisory item(s) remain auditable."})
    if state.assembly is None:
        items.append({"code": "media_not_produced", "message": "Voice, visuals, assembly, and final review have not been produced yet."})
    return tuple(items)


def _forecast_has_hard_limit(forecast: Mapping[str, Any]) -> bool:
    budget = forecast.get("budget")
    return (
        isinstance(budget, Mapping)
        and (budget.get("hard_limit_usd") is not None or budget.get("status") == "blocked")
    )


def _forecast_budget_status(forecast: Mapping[str, Any]) -> str:
    budget = forecast.get("budget")
    return str(budget.get("status", "missing")) if isinstance(budget, Mapping) else "missing"


def _approval_status(
    decision: Mapping[str, Any],
    *,
    fingerprint: str,
    ready: bool,
    required: bool,
) -> str:
    if not ready:
        return "blocked"
    if not required:
        return "not_required"
    if not decision:
        return "awaiting_approval"
    if decision.get("checkpoint_fingerprint") != fingerprint:
        return "stale"
    if decision.get("decision") == "approved" and decision.get("approved") is True:
        return "approved"
    if decision.get("decision") == "revision_requested":
        return "revision_requested"
    return "awaiting_approval"


def _next_action(
    context: PipelineContext,
    *,
    ready: bool,
    required: bool,
    approval_status: str,
) -> str:
    episode = context.project.root
    if not ready:
        return f"Resolve failed checks in cache/plans/{CHECKPOINT_PLAN}.json, then rerun `obify plan {episode}`."
    if not required:
        return f"Run `obify prepare {episode}`."
    if approval_status == "approved":
        return f"Run `obify prepare {episode}`."
    if approval_status == "revision_requested":
        return f"Revise the plan, rerun `obify plan {episode}`, and review the new checkpoint."
    return f"Run `obify preproduction approve {episode} --note \"Approved for production.\"`."


def _preproduction_settings(settings: Mapping[str, Any]) -> dict[str, Any]:
    quality = settings.get("quality") if isinstance(settings.get("quality"), Mapping) else {}
    value = quality.get("preproduction") if isinstance(quality, Mapping) else None
    if not isinstance(value, Mapping):
        value = settings.get("preproduction")
    return dict(value) if isinstance(value, Mapping) else {}


def _artifact_mapping(state: PipelineState, name: str) -> dict[str, Any]:
    value = state.artifacts.get(name)
    return dict(value) if isinstance(value, Mapping) else {}


def _fingerprint(value: Any) -> str:
    encoded = json.dumps(_jsonable(value), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return _jsonable(asdict(value))
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    return value


def _preview(value: object, *, limit: int = 180) -> str:
    text = " ".join(str(value or "").split()).strip()
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def _float_or_none(value: object) -> float | None:
    if isinstance(value, bool) or value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None
