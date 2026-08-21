from __future__ import annotations

from typing import Any, Mapping

from obify.domain import ReviewFinding
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.plan.strategy.handoff import episode_strategy_from_state
from obify.quality.market_creative_review import market_creative_review_summary
from obify.quality.packaging_promise import build_packaging_to_promise_report
from obify.quality.requirement_coverage import (
    build_research_to_script_requirement_report,
)
from obify.quality.source_grounding import build_source_grounding_report
from obify.quality.strategy_review import strategy_quality_from_state_artifacts


def build_opportunity_release_report(state: PipelineState) -> dict[str, Any]:
    """Summarize whether a selected opportunity survived the full plan pipeline."""

    strategy = episode_strategy_from_state(state)
    preview = _preview_contract(state)
    if not preview:
        return {
            "kind": "obify.v2.opportunity_release_gate",
            "status": "not_applicable",
            "ready": True,
            "required": False,
            "summary": "No selected opportunity preview requires an intelligence release gate.",
            "next_action": "Continue with the standard production and review workflow.",
            "check_count": 0,
            "passed_check_count": 0,
            "score": 1.0,
            "checks": (),
            "issues": (),
            "components": {},
        }

    opportunity_id = _clean(
        strategy.opportunity_id if strategy is not None else preview.get("opportunity_id")
    )
    preview_id = _clean(preview.get("preview_id"))
    research_contract = _research_contract(state)
    requirement_coverage = build_research_to_script_requirement_report(state)
    source_grounding = build_source_grounding_report(state)
    packaging = build_packaging_to_promise_report(state)
    market = market_creative_review_summary(state)
    strategy_quality = strategy_quality_from_state_artifacts(state.artifacts)
    plan_quality = _mapping(state.artifacts.get("plan_quality"))
    evidence_requirements = _strings(preview.get("evidence_requirements"))
    research_required = bool(evidence_requirements)

    opportunity_trace = {
        "strategy": opportunity_id,
        "preview": _clean(preview.get("opportunity_id")),
        "research": _clean(research_contract.get("opportunity_id")),
        "coverage": _clean(requirement_coverage.get("opportunity_id")),
        "packaging": _clean(packaging.get("opportunity_id")),
    }
    preview_trace = {
        "preview": preview_id,
        "research": _clean(research_contract.get("preview_id")),
        "coverage": _clean(requirement_coverage.get("preview_id")),
        "packaging": _clean(packaging.get("preview_id")),
    }
    checks = (
        _check(
            "selected_strategy_present",
            strategy is not None and bool(opportunity_id) and bool(preview_id),
            severity="error",
            message="The selected opportunity strategy or preview identity is missing.",
            fix_hint="Reselect the creator-approved preview and rebuild EpisodeStrategyBrief.",
            review_finding=True,
            detail=f"opportunity_id={opportunity_id or '-'} preview_id={preview_id or '-'}",
        ),
        _check(
            "research_contract_present",
            not research_required or bool(research_contract),
            required=research_required,
            severity="error",
            message="The selected opportunity has no independent research contract.",
            fix_hint="Run the selected-opportunity research stage before continuing production.",
            review_finding=True,
            detail=(
                f"required={str(research_required).lower()} "
                f"requirements={len(evidence_requirements)}"
            ),
        ),
        _check(
            "opportunity_identity_continuity",
            _trace_matches(opportunity_trace, opportunity_id, required=research_required),
            severity="error",
            message="The selected opportunity ID changed or disappeared between pipeline contracts.",
            fix_hint="Regenerate downstream artifacts from the current selected opportunity.",
            review_finding=True,
            detail=_trace_detail(opportunity_trace),
        ),
        _check(
            "preview_identity_continuity",
            _trace_matches(preview_trace, preview_id, required=research_required),
            severity="error",
            message="The selected preview ID changed or disappeared between pipeline contracts.",
            fix_hint="Regenerate research, script, and packaging from the creator-selected preview.",
            review_finding=True,
            detail=_trace_detail(preview_trace),
        ),
        _check(
            "independent_research_resolution",
            not research_required or research_contract.get("status") == "ready",
            required=research_required,
            severity="warning",
            message="One or more selected evidence requirements remain unresolved or conflicting.",
            fix_hint="Resolve them with independent evidence or keep the uncertainty explicit in the video.",
            detail=f"status={research_contract.get('status', 'not_applicable')}",
        ),
        _check(
            "research_to_script_coverage",
            bool(requirement_coverage.get("ready")),
            required=bool(requirement_coverage.get("required")),
            severity="error",
            message="Selected research requirements did not survive into the script safely.",
            fix_hint="Resolve the research-to-script requirement coverage findings.",
            detail=(
                f"status={requirement_coverage.get('status')} "
                f"issues={requirement_coverage.get('issue_count', 0)}"
            ),
        ),
        _check(
            "source_grounding",
            bool(source_grounding.get("ready")),
            required=bool(source_grounding.get("required")),
            severity="error",
            message="The selected opportunity is not source-grounded through the creative handoff.",
            fix_hint="Resolve source-grounding and evidence-binding findings before release.",
            detail=(
                f"status={source_grounding.get('status')} "
                f"issues={source_grounding.get('issue_count', 0)}"
            ),
        ),
        _check(
            "plan_quality",
            plan_quality.get("status") in {"approved", "revise"},
            severity="error",
            message="Planning quality is missing or blocked for the selected opportunity.",
            fix_hint="Rerun plan quality and resolve all blocking planning findings.",
            review_finding=True,
            detail=f"status={plan_quality.get('status', 'missing')}",
        ),
        _check(
            "packaging_to_promise",
            bool(packaging.get("ready")),
            severity="error",
            message="The final package no longer preserves the selected promise.",
            fix_hint="Resolve the packaging-to-promise validation findings.",
            detail=(
                f"status={packaging.get('status')} "
                f"issues={packaging.get('issue_count', 0)}"
            ),
        ),
        _check(
            "market_originality",
            market.get("status") != "blocked",
            required=market.get("status") != "not_applicable",
            severity="error",
            message="The final creative package violates a market differentiation or no-copying rule.",
            fix_hint="Resolve market creative review findings and rebuild the final package.",
            detail=f"status={market.get('status', 'not_applicable')}",
        ),
        _check(
            "strategy_quality",
            strategy_quality is None or strategy_quality.status in {"ready", "advisory"},
            required=strategy_quality is not None,
            severity="warning",
            message="The selected strategy quality report is not usable.",
            fix_hint="Refresh the channel strategy and rerun opportunity selection.",
            detail=(
                f"status={strategy_quality.status}"
                if strategy_quality is not None
                else "status=not_available"
            ),
        ),
    )
    issues = tuple(
        {
            "severity": item["severity"],
            "code": item["code"],
            "message": item["message"],
            "fix_hint": item["fix_hint"],
            "review_finding": item["review_finding"],
        }
        for item in checks
        if item["required"] and not item["passed"]
    )
    blockers = tuple(item for item in issues if item["severity"] == "error")
    status = "blocked" if blockers else "advisory" if issues else "ready"
    required_checks = tuple(item for item in checks if item["required"])
    passed_count = sum(bool(item["passed"]) for item in required_checks)
    score = passed_count / len(required_checks) if required_checks else 1.0
    return {
        "kind": "obify.v2.opportunity_release_gate",
        "status": status,
        "ready": not blockers,
        "required": True,
        "opportunity_id": opportunity_id,
        "preview_id": preview_id,
        "summary": _summary(status, issues),
        "next_action": _next_action(status),
        "check_count": len(required_checks),
        "passed_check_count": passed_count,
        "score": round(score, 3),
        "blocking_issue_count": len(blockers),
        "issue_count": len(issues),
        "checks": checks,
        "issues": issues,
        "identity": {
            "opportunity": opportunity_trace,
            "preview": preview_trace,
        },
        "components": {
            "research_contract_status": research_contract.get("status", "not_applicable"),
            "requirement_coverage_status": requirement_coverage.get("status"),
            "source_grounding_status": source_grounding.get("status"),
            "plan_quality_status": plan_quality.get("status", "missing"),
            "packaging_promise_status": packaging.get("status"),
            "market_creative_status": market.get("status"),
            "strategy_quality_status": (
                strategy_quality.status if strategy_quality is not None else "not_available"
            ),
        },
    }


def opportunity_release_findings(
    report: Mapping[str, Any],
) -> tuple[ReviewFinding, ...]:
    """Return only release findings not already emitted by component reviews."""

    return tuple(
        ReviewFinding(
            severity=str(item.get("severity") or "warning"),
            category="publishability",
            message=str(item.get("message") or "Opportunity release gate failed."),
            fix_hint=str(item.get("fix_hint") or "Resolve the opportunity release report."),
        )
        for item in report.get("issues", ())
        if isinstance(item, Mapping) and item.get("review_finding") is True
    )


def _preview_contract(state: PipelineState) -> Mapping[str, Any]:
    strategy = episode_strategy_from_state(state)
    if strategy is not None:
        value = strategy.metadata.get("opportunity_preview_contract")
        if isinstance(value, Mapping):
            return value
    package = state.publish_package
    if package is not None and isinstance(package.metadata, dict):
        value = package.metadata.get("opportunity_preview_contract")
        if isinstance(value, Mapping):
            return value
    return {}


def _research_contract(state: PipelineState) -> Mapping[str, Any]:
    if state.research is None or not isinstance(state.research.metadata, dict):
        return {}
    value = state.research.metadata.get("selected_opportunity_research_contract")
    return value if isinstance(value, Mapping) else {}


def _trace_matches(
    trace: Mapping[str, str],
    expected: str,
    *,
    required: bool,
) -> bool:
    if not expected:
        return False
    required_keys = {"strategy", "preview", "packaging"}
    if "strategy" not in trace:
        required_keys = {"preview", "packaging"}
    if required:
        required_keys.update({"research", "coverage"})
    return all(trace.get(key) == expected for key in required_keys)


def _trace_detail(trace: Mapping[str, str]) -> str:
    return " ".join(f"{key}={value or '-'}" for key, value in trace.items())


def _check(
    code: str,
    passed: bool,
    *,
    severity: str,
    message: str,
    fix_hint: str,
    detail: str,
    required: bool = True,
    review_finding: bool = False,
) -> dict[str, Any]:
    if not required:
        status = "not_applicable"
    elif passed:
        status = "passed"
    else:
        status = "failed"
    return {
        "code": code,
        "required": required,
        "passed": bool(passed),
        "status": status,
        "severity": severity,
        "message": message,
        "fix_hint": fix_hint,
        "detail": detail,
        "review_finding": review_finding,
    }


def _summary(status: str, issues: tuple[dict[str, Any], ...]) -> str:
    if status == "ready":
        return "The selected opportunity preserved its evidence, promise, and differentiation through packaging."
    if status == "advisory":
        return f"The selected opportunity is releasable with {len(issues)} advisory issue(s)."
    return f"The selected opportunity release gate has {sum(item['severity'] == 'error' for item in issues)} blocking issue(s)."


def _next_action(status: str) -> str:
    if status == "ready":
        return "Continue production and final human review."
    if status == "advisory":
        return "Review the advisory evidence or strategy gaps before publishing."
    return "Fix the failed handoff or component gate, then rebuild downstream artifacts."


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _strings(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        return (_clean(value),) if _clean(value) else ()
    if isinstance(value, (list, tuple)):
        return tuple(_clean(item) for item in value if _clean(item))
    return ()


def _clean(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()
