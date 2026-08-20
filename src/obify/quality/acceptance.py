from __future__ import annotations

from typing import Any, Literal

from obify.pipeline.context import PipelineContext
from obify.pipeline.presets import ProductionPipelineOptions, production_stage_by_name
from obify.pipeline.state import PipelineState
from obify.quality.approval import (
    ReadinessProfileName,
    build_publish_readiness_report,
    readiness_policy_for_profile,
)
from obify.quality.continuity_proof import build_continuity_proof_report


DEFAULT_ACCEPTANCE_PROFILES: tuple[ReadinessProfileName, ...] = ("draft", "pilot", "publish")
DEFAULT_ACCEPTANCE_PRODUCTION_MODES: tuple[str, ...] = ("ffmpeg",)
AcceptanceReleaseLevel = Literal["draft", "pilot", "publish"]
DEFAULT_ACCEPTANCE_RELEASE_LEVELS: tuple[AcceptanceReleaseLevel, ...] = (
    "draft",
    "pilot",
    "publish",
)


def build_production_acceptance_matrix(
    context: PipelineContext,
    state: PipelineState,
    *,
    profiles: tuple[ReadinessProfileName, ...] = DEFAULT_ACCEPTANCE_PROFILES,
    production_modes: tuple[str, ...] = DEFAULT_ACCEPTANCE_PRODUCTION_MODES,
) -> dict[str, Any]:
    """Build the repeatable production acceptance matrix for one persisted episode."""

    cases = tuple(
        _acceptance_case(
            context,
            state,
            profile=profile,
            production_mode=production_mode,
        )
        for profile in profiles
        for production_mode in production_modes
    )
    failed_cases = tuple(case for case in cases if case["status"] != "passed")
    matrix = {
        "kind": "obify.v2.production_acceptance_matrix",
        "case_count": len(cases),
        "passed_count": sum(1 for case in cases if case["status"] == "passed"),
        "failed_count": len(failed_cases),
        "profiles": profiles,
        "production_modes": production_modes,
        "status": "passed" if not failed_cases else "failed",
        "cases": cases,
        "failed_cases": failed_cases,
    }
    release_bars = {
        level: evaluate_acceptance_release_bar(matrix, target=level)
        for level in DEFAULT_ACCEPTANCE_RELEASE_LEVELS
    }
    matrix["release_bars"] = release_bars
    matrix["release_status"] = release_bars["publish"]["status"]
    return matrix


def evaluate_acceptance_release_bar(
    matrix: dict[str, Any],
    *,
    target: AcceptanceReleaseLevel = "publish",
) -> dict[str, Any]:
    """Evaluate the minimum required matrix cases for a release level."""

    if target not in DEFAULT_ACCEPTANCE_RELEASE_LEVELS:
        raise ValueError(f"unsupported acceptance release target: {target}")
    required_case_ids = _release_required_case_ids(
        target,
    )
    case_by_id = {
        _case_id(case.get("profile", ""), case.get("production_mode", "")): case
        for case in matrix.get("cases", ())
        if isinstance(case, dict)
    }
    required_cases = tuple(
        _release_case_summary(case_by_id.get(case_id), case_id=case_id)
        for case_id in required_case_ids
    )
    failed_required_cases = tuple(case for case in required_cases if case["status"] != "passed")
    optional_cases = tuple(
        _release_case_summary(
            case, case_id=_case_id(case.get("profile", ""), case.get("production_mode", ""))
        )
        for case in matrix.get("cases", ())
        if isinstance(case, dict)
        and _case_id(case.get("profile", ""), case.get("production_mode", ""))
        not in required_case_ids
    )
    status = "passed" if not failed_required_cases else "failed"
    return {
        "kind": "obify.v2.acceptance_release_bar",
        "target": target,
        "status": status,
        "ready": status == "passed",
        "required_case_count": len(required_cases),
        "passed_required_case_count": sum(
            1 for case in required_cases if case["status"] == "passed"
        ),
        "failed_required_case_count": len(failed_required_cases),
        "required_cases": required_cases,
        "failed_required_cases": failed_required_cases,
        "optional_case_count": len(optional_cases),
        "optional_cases": optional_cases,
        "summary": _release_summary(target, failed_required_cases),
        "next_action": (
            "Proceed to a real-channel production run."
            if status == "passed"
            else "Fix the failed required acceptance case(s), then rerun obify acceptance matrix."
        ),
    }


def _release_required_case_ids(
    target: AcceptanceReleaseLevel,
) -> tuple[str, ...]:
    profile_order: dict[AcceptanceReleaseLevel, tuple[ReadinessProfileName, ...]] = {
        "draft": ("draft",),
        "pilot": ("draft", "pilot"),
        "publish": ("draft", "pilot", "publish"),
    }
    production_modes = ["ffmpeg"]
    return tuple(
        _case_id(profile, mode) for profile in profile_order[target] for mode in production_modes
    )


def _release_case_summary(case: dict[str, Any] | None, *, case_id: str) -> dict[str, Any]:
    if case is None:
        profile, production_mode = _split_case_id(case_id)
        return {
            "case_id": case_id,
            "profile": profile,
            "production_mode": production_mode,
            "status": "missing",
            "failed_check_count": 1,
            "failed_checks": (
                {
                    "id": "acceptance_case_missing",
                    "label": "Required acceptance case is missing",
                    "detail": f"{case_id} was not present in the matrix.",
                },
            ),
        }
    failed_checks = tuple(
        {
            "id": check.get("id", "unknown"),
            "label": check.get("label", check.get("id", "unknown")),
            "detail": check.get("detail", "-"),
        }
        for check in case.get("failed_checks", ())
        if isinstance(check, dict)
    )
    return {
        "case_id": case_id,
        "profile": case.get("profile", _split_case_id(case_id)[0]),
        "production_mode": case.get("production_mode", _split_case_id(case_id)[1]),
        "status": case.get("status", "unknown"),
        "failed_check_count": case.get("failed_check_count", len(failed_checks)),
        "failed_checks": failed_checks,
        "readiness_status": case.get("readiness_status", "unknown"),
    }


def _release_summary(
    target: AcceptanceReleaseLevel, failed_required_cases: tuple[dict[str, Any], ...]
) -> str:
    if not failed_required_cases:
        return f"{target}-ready release bar passed."
    first = failed_required_cases[0]
    return (
        f"{target}-ready release bar failed at {first['profile']}/{first['production_mode']} "
        f"with {first['failed_check_count']} failed check(s)."
    )


def _case_id(profile: object, production_mode: object) -> str:
    return f"{profile}/{production_mode}"


def _split_case_id(case_id: str) -> tuple[str, str]:
    if "/" not in case_id:
        return case_id, ""
    profile, production_mode = case_id.split("/", 1)
    return profile, production_mode


def _acceptance_case(
    context: PipelineContext,
    state: PipelineState,
    *,
    profile: ReadinessProfileName,
    production_mode: str,
) -> dict[str, Any]:
    readiness_policy = readiness_policy_for_profile(profile)
    options = ProductionPipelineOptions(
        production_mode=production_mode,  # type: ignore[arg-type]
        readiness_policy=readiness_policy,
    )
    stages = production_stage_by_name(options)
    render_stage = _milestone_step(stages, "render", "render")
    assembly_stage = _milestone_step(stages, "finalize", "assembly")
    review_stage = _milestone_step(stages, "review", "review")
    readiness = build_publish_readiness_report(
        context,
        state,
        decision=state.approval.decision if state.approval is not None else None,
        policy=readiness_policy,
    )
    checks = (
        _renderer_check(production_mode, render_stage.available_renderers),
        _continuity_proof_check(context, state),
        _stage_flag_check(
            "rendered_assembly_enforced",
            "Assembly stage follows readiness policy",
            expected=readiness_policy.require_rendered_assembly,
            actual=assembly_stage.require_rendered,
        ),
        _stage_flag_check(
            "quality_reviewer_enforced",
            "Review stage follows readiness policy",
            expected=readiness_policy.enforce_quality_reviewer,
            actual=review_stage.enforce_quality_reviewer,
        ),
        _readiness_report_check(readiness),
    )
    failed_checks = tuple(
        check for check in checks if check["required"] and check["passed"] is not True
    )
    return {
        "profile": profile,
        "production_mode": production_mode,
        "status": "passed" if not failed_checks else "failed",
        "failed_check_count": len(failed_checks),
        "checks": checks,
        "failed_checks": failed_checks,
        "readiness_status": readiness["status"],
        "readiness_failed_required_check_count": readiness["failed_required_check_count"],
        "available_renderers": tuple(render_stage.available_renderers),
        "unavailable_renderer_policy": render_stage.unavailable_renderer_policy,
    }


def _milestone_step(stages: dict[str, object], milestone: str, step_name: str) -> Any:
    stage = stages[milestone]
    steps = getattr(stage, "steps", ())
    for step in steps:
        if getattr(step, "name", None) == step_name:
            return step
    raise ValueError(f"Milestone {milestone!r} has no internal step {step_name!r}.")


def _renderer_check(production_mode: str, available_renderers: tuple[str, ...]) -> dict[str, Any]:
    required_renderer = "ffmpeg"
    passed = required_renderer in available_renderers
    return {
        "id": "renderer_available",
        "label": f"{required_renderer} renderer available",
        "required": True,
        "passed": passed,
        "status": "passed" if passed else "failed",
        "detail": f"available={', '.join(available_renderers) or '-'}",
    }


def _continuity_proof_check(context: PipelineContext, state: PipelineState) -> dict[str, Any]:
    proof = build_continuity_proof_report(state, project_root=context.project.root)
    passed = proof.get("ready") is True
    return {
        "id": "character_continuity",
        "label": "Character continuity proof is not blocked",
        "required": True,
        "passed": passed,
        "status": "passed" if passed else "failed",
        "detail": (
            f"status={proof.get('status', 'unknown')} "
            f"requests={proof.get('character_request_count', 0)} "
            f"issues={proof.get('issue_count', 0)}"
        ),
        "proof_status": proof.get("status", "unknown"),
        "character_request_count": proof.get("character_request_count", 0),
        "issue_count": proof.get("issue_count", 0),
    }


def _stage_flag_check(id: str, label: str, *, expected: bool, actual: bool) -> dict[str, Any]:
    passed = expected == actual
    return {
        "id": id,
        "label": label,
        "required": True,
        "passed": passed,
        "status": "passed" if passed else "failed",
        "detail": f"expected={str(expected).lower()} actual={str(actual).lower()}",
    }


def _readiness_report_check(readiness: dict[str, Any]) -> dict[str, Any]:
    passed = int(readiness.get("failed_required_check_count") or 0) == 0
    return {
        "id": "publish_readiness",
        "label": "Publish readiness checks pass",
        "required": True,
        "passed": passed,
        "status": "passed" if passed else "failed",
        "detail": (
            f"status={readiness.get('status', 'unknown')} "
            f"failed={readiness.get('failed_required_check_count', 0)}"
        ),
    }
