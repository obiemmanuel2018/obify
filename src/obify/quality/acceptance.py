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


DEFAULT_ACCEPTANCE_PROFILES: tuple[ReadinessProfileName, ...] = ("draft", "pilot", "publish")
DEFAULT_ACCEPTANCE_PRODUCTION_MODES: tuple[str, ...] = ("ffmpeg", "after_effects", "hybrid")
AcceptanceReleaseLevel = Literal["draft", "pilot", "publish"]
DEFAULT_ACCEPTANCE_RELEASE_LEVELS: tuple[AcceptanceReleaseLevel, ...] = ("draft", "pilot", "publish")


def build_production_acceptance_matrix(
    context: PipelineContext,
    state: PipelineState,
    *,
    profiles: tuple[ReadinessProfileName, ...] = DEFAULT_ACCEPTANCE_PROFILES,
    production_modes: tuple[str, ...] = DEFAULT_ACCEPTANCE_PRODUCTION_MODES,
    use_after_effects_renderer_shell: bool = False,
) -> dict[str, Any]:
    """Build the repeatable production acceptance matrix for one persisted episode."""

    cases = tuple(
        _acceptance_case(
            context,
            state,
            profile=profile,
            production_mode=production_mode,
            use_after_effects_renderer_shell=use_after_effects_renderer_shell,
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
        "use_after_effects_renderer_shell": use_after_effects_renderer_shell,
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
        use_after_effects_renderer_shell=bool(matrix.get("use_after_effects_renderer_shell")),
    )
    case_by_id = {
        _case_id(case.get("profile", ""), case.get("production_mode", "")): case
        for case in matrix.get("cases", ())
        if isinstance(case, dict)
    }
    required_cases = tuple(
        _release_case_summary(case_by_id.get(case_id), case_id=case_id) for case_id in required_case_ids
    )
    failed_required_cases = tuple(case for case in required_cases if case["status"] != "passed")
    optional_cases = tuple(
        _release_case_summary(case, case_id=_case_id(case.get("profile", ""), case.get("production_mode", "")))
        for case in matrix.get("cases", ())
        if isinstance(case, dict)
        and _case_id(case.get("profile", ""), case.get("production_mode", "")) not in required_case_ids
    )
    status = "passed" if not failed_required_cases else "failed"
    return {
        "kind": "obify.v2.acceptance_release_bar",
        "target": target,
        "status": status,
        "ready": status == "passed",
        "required_case_count": len(required_cases),
        "passed_required_case_count": sum(1 for case in required_cases if case["status"] == "passed"),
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
    *,
    use_after_effects_renderer_shell: bool,
) -> tuple[str, ...]:
    profile_order: dict[AcceptanceReleaseLevel, tuple[ReadinessProfileName, ...]] = {
        "draft": ("draft",),
        "pilot": ("draft", "pilot"),
        "publish": ("draft", "pilot", "publish"),
    }
    production_modes = ["ffmpeg", "hybrid"]
    if use_after_effects_renderer_shell:
        production_modes.append("after_effects")
    return tuple(_case_id(profile, mode) for profile in profile_order[target] for mode in production_modes)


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


def _release_summary(target: AcceptanceReleaseLevel, failed_required_cases: tuple[dict[str, Any], ...]) -> str:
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
    use_after_effects_renderer_shell: bool,
) -> dict[str, Any]:
    readiness_policy = readiness_policy_for_profile(profile)
    options = ProductionPipelineOptions(
        production_mode=production_mode,  # type: ignore[arg-type]
        readiness_policy=readiness_policy,
        use_after_effects_renderer_shell=use_after_effects_renderer_shell,
    )
    stages = production_stage_by_name(options)
    render_stage = stages["render"]
    template_direction_stage = stages["template_direction"]
    readiness = build_publish_readiness_report(
        context,
        state,
        decision=state.approval.decision if state.approval is not None else None,
        policy=readiness_policy,
    )
    checks = (
        _renderer_check(production_mode, render_stage.available_renderers),
        _stage_flag_check(
            "template_readiness_enforced",
            "Template readiness stage follows readiness policy",
            expected=readiness_policy.require_template_ready,
            actual=stages["template_readiness"].enforce,
        ),
        _stage_flag_check(
            "visual_quality_enforced",
            "Visual repair stage follows readiness policy",
            expected=readiness_policy.require_visual_quality_review,
            actual=stages["visual_repair"].enforce,
        ),
        _stage_flag_check(
            "rendered_assembly_enforced",
            "Assembly stage follows readiness policy",
            expected=readiness_policy.require_rendered_assembly,
            actual=stages["assembly"].require_rendered,
        ),
        _stage_flag_check(
            "quality_reviewer_enforced",
            "Review stage follows readiness policy",
            expected=readiness_policy.enforce_quality_reviewer,
            actual=stages["review"].enforce_quality_reviewer,
        ),
        _readiness_report_check(readiness),
    )
    failed_checks = tuple(check for check in checks if check["required"] and check["passed"] is not True)
    return {
        "profile": profile,
        "production_mode": production_mode,
        "status": "passed" if not failed_checks else "failed",
        "failed_check_count": len(failed_checks),
        "checks": checks,
        "failed_checks": failed_checks,
        "readiness_status": readiness["status"],
        "readiness_failed_required_check_count": readiness["failed_required_check_count"],
        "renderer_preference": tuple(template_direction_stage.renderer_preference),
        "available_renderers": tuple(render_stage.available_renderers),
        "unavailable_renderer_policy": render_stage.unavailable_renderer_policy,
    }


def _renderer_check(production_mode: str, available_renderers: tuple[str, ...]) -> dict[str, Any]:
    required_renderer = "after_effects" if production_mode == "after_effects" else "ffmpeg"
    passed = required_renderer in available_renderers
    return {
        "id": "renderer_available",
        "label": f"{required_renderer} renderer available",
        "required": True,
        "passed": passed,
        "status": "passed" if passed else "failed",
        "detail": f"available={', '.join(available_renderers) or '-'}",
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
