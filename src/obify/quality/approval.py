from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.research import research_validation_issues


ApprovalDecision = Literal["approve", "approve_with_notes", "revision_requested"]
FinalPublishStatus = Literal["publish_ready", "needs_revision", "blocked", "needs_human_approval"]
ReadinessProfileName = Literal["draft", "pilot", "publish"]


@dataclass(frozen=True)
class PublishReadinessPolicy:
    """Channel policy for deciding when a production is actually publish-ready."""

    profile: ReadinessProfileName = "publish"
    require_human_approval: bool = True
    require_zero_warning_review: bool = False
    require_rendered_assembly: bool = True
    require_media_ready: bool = False
    require_real_media: bool = False
    require_real_voiceover: bool = False
    require_template_ready: bool = False
    require_visual_quality_review: bool = False
    enforce_quality_reviewer: bool = False
    require_source_grounding: bool = False


def readiness_policy_for_profile(profile: ReadinessProfileName = "publish", **overrides: bool) -> PublishReadinessPolicy:
    """Return Obify's built-in readiness policy for draft, pilot, or publish runs."""

    if profile == "draft":
        policy = PublishReadinessPolicy(
            profile=profile,
            require_human_approval=False,
            require_zero_warning_review=False,
            require_rendered_assembly=False,
            require_media_ready=False,
            require_real_media=False,
            require_real_voiceover=False,
            require_template_ready=False,
            require_visual_quality_review=False,
            enforce_quality_reviewer=False,
        )
    elif profile == "pilot":
        policy = PublishReadinessPolicy(
            profile=profile,
            require_human_approval=True,
            require_zero_warning_review=True,
            require_rendered_assembly=True,
            require_media_ready=False,
            require_real_media=False,
            require_real_voiceover=True,
            require_template_ready=True,
            require_visual_quality_review=True,
            enforce_quality_reviewer=False,
        )
    elif profile == "publish":
        policy = PublishReadinessPolicy(
            profile=profile,
            require_human_approval=True,
            require_zero_warning_review=True,
            require_rendered_assembly=True,
            require_media_ready=True,
            require_real_media=True,
            require_real_voiceover=True,
            require_template_ready=True,
            require_visual_quality_review=True,
            enforce_quality_reviewer=True,
        )
    else:
        raise ValueError("readiness profile must be draft, pilot, or publish")
    for key, value in overrides.items():
        if key == "profile":
            continue
        if not hasattr(policy, key):
            raise ValueError(f"unknown readiness policy field: {key}")
        policy = replace(policy, **{key: value})
    return policy


def build_publish_gate(
    context: PipelineContext,
    state: PipelineState,
    *,
    decision: ApprovalDecision | None = None,
    policy: PublishReadinessPolicy | None = None,
) -> dict:
    """Return the explicit technical, creative, and publish gates for an episode."""

    output_path = _final_output_path(context, state)
    final_output_exists = output_path is not None and output_path.exists()
    automated_review_passed = state.review.passed if state.review is not None else False
    technical_passed = state.assembly is not None and final_output_exists and automated_review_passed
    creative_approved = decision in {"approve", "approve_with_notes"}
    revision_requested = decision == "revision_requested"
    publish_approved = technical_passed and creative_approved
    gate = {
        "technical_passed": technical_passed,
        "final_assembly_present": state.assembly is not None,
        "final_output_exists": final_output_exists,
        "automated_review_passed": automated_review_passed,
        "creative_approved": creative_approved,
        "human_decision": decision,
        "human_publish_approved": creative_approved,
        "revision_requested": revision_requested,
        "publish_approved": publish_approved,
        "publishable": publish_approved,
        "status": _gate_status(
            technical_passed=technical_passed,
            creative_approved=creative_approved,
            revision_requested=revision_requested,
        ),
        "final_output_path": context.project.relative_path(output_path) if output_path is not None else None,
        "media_preflight_ready": _media_preflight_ready(context),
        "review_summary": state.review.summary if state.review is not None else None,
    }
    final_decision = build_final_publish_decision(state, gate=gate, policy=policy)
    return {
        **gate,
        "publishable": final_decision["publishable"],
        "final_status": final_decision["status"],
        "final_decision": final_decision,
        "readiness_policy": final_decision["policy"],
    }


def build_publish_readiness_report(
    context: PipelineContext,
    state: PipelineState,
    *,
    decision: ApprovalDecision | None = None,
    policy: PublishReadinessPolicy | None = None,
) -> dict[str, Any]:
    """Explain the active readiness policy and every publish decision check."""

    policy = policy or _default_readiness_policy()
    gate = build_publish_gate(context, state, decision=decision, policy=policy)
    checks = _readiness_checks(context, state, gate=gate, policy=policy)
    failed_required = tuple(check for check in checks if check["required"] and check["passed"] is not True)
    final_decision = gate["final_decision"]
    return {
        "kind": "obify.v2.publish_readiness",
        "status": final_decision["status"],
        "publishable": final_decision["publishable"],
        "reason": final_decision["reason"],
        "next_action": final_decision["next_action"],
        "profile": policy.profile,
        "policy": final_decision["policy"],
        "required_check_count": sum(1 for check in checks if check["required"]),
        "failed_required_check_count": len(failed_required),
        "checks": checks,
        "failed_required_checks": failed_required,
        "gate": gate,
    }


def build_final_publish_decision(
    state: PipelineState,
    *,
    gate: dict[str, Any],
    policy: PublishReadinessPolicy | None = None,
) -> dict[str, Any]:
    """Return the final V2 publish decision across technical, agent, and human signals."""

    policy = policy or _default_readiness_policy()
    blockers = _technical_blockers(gate, policy=policy)
    blockers.extend(_policy_blockers(state, gate=gate, policy=policy))
    reviewer_status = _quality_reviewer_status(state)
    reviewer_reason = _quality_reviewer_reason(state)
    human_decision = gate.get("human_decision")
    if reviewer_status == "blocked":
        blockers.append(reviewer_reason or "Quality Reviewer blocked publishing.")
    if blockers:
        return _final_decision(
            status="blocked",
            publishable=False,
            reason=blockers[0],
            blockers=blockers,
            next_action="Fix blocking technical or creative issues, then rerun review.",
            gate=gate,
            reviewer_status=reviewer_status,
            policy=policy,
        )
    if human_decision == "revision_requested":
        return _final_decision(
            status="needs_revision",
            publishable=False,
            reason="Human review requested revisions.",
            blockers=(),
            next_action="Apply the requested revision, rerun review, and request approval again.",
            gate=gate,
            reviewer_status=reviewer_status,
            policy=policy,
        )
    if policy.enforce_quality_reviewer and reviewer_status == "revise" and not gate.get("creative_approved"):
        return _final_decision(
            status="needs_revision",
            publishable=False,
            reason=reviewer_reason or "Quality Reviewer requested creative revision.",
            blockers=(),
            next_action="Address the Quality Reviewer recommendation or request a human override approval.",
            gate=gate,
            reviewer_status=reviewer_status,
            policy=policy,
        )
    if gate.get("publish_approved") or (gate.get("technical_passed") and not policy.require_human_approval):
        return _final_decision(
            status="publish_ready",
            publishable=True,
            reason=(
                "Technical review passed and human approval is recorded."
                if policy.require_human_approval
                else "Technical review passed under a no-human-approval readiness policy."
            ),
            blockers=(),
            next_action="Package and schedule the video for publishing.",
            gate=gate,
            reviewer_status=reviewer_status,
            policy=policy,
        )
    return _final_decision(
        status="needs_human_approval",
        publishable=False,
        reason="Technical review passed; human publish approval is still required.",
        blockers=(),
        next_action="Review the final video and record approve, approve_with_notes, or revision_requested.",
        gate=gate,
        reviewer_status=reviewer_status,
        policy=policy,
    )


def write_human_approval(
    context: PipelineContext,
    state: PipelineState,
    *,
    decision: ApprovalDecision,
    note: str | None = None,
    policy: PublishReadinessPolicy | None = None,
) -> Path:
    if state.assembly is None:
        raise ValueError("Final assembly is missing; render and assembly must complete before approval.")
    output_path = context.project.resolve(state.assembly.output_path)
    if not output_path.exists():
        raise ValueError(f"Final output is missing: {output_path}")
    if decision in {"approve", "approve_with_notes"} and (state.review is None or not state.review.passed):
        raise ValueError("Automated review must pass before an episode can be approved for publish.")
    if decision in {"approve_with_notes", "revision_requested"} and not (note and note.strip()):
        raise ValueError(f"A non-empty note is required for decision {decision!r}.")
    path = context.cache.review_artifact("human-approval")
    gate = build_publish_gate(context, state, decision=decision, policy=policy)
    if decision in {"approve", "approve_with_notes"} and not gate["final_decision"]["publishable"]:
        raise ValueError(f"Publish readiness policy blocks approval: {gate['final_decision']['reason']}")
    payload = {
        "kind": "obify.v2.human_approval",
        "decision": decision,
        "publishable": gate["publishable"],
        "note": note.strip() if note else None,
        "final_output_path": context.project.relative_path(output_path),
        "technical_passed": gate["technical_passed"],
        "review_passed": state.review.passed if state.review is not None else False,
        "review_summary": state.review.summary if state.review is not None else None,
        "creative_approved": gate["creative_approved"],
        "human_publish_approved": gate["human_publish_approved"],
        "revision_requested": gate["revision_requested"],
        "publish_approved": gate["publish_approved"],
        "final_status": gate["final_status"],
        "final_decision": gate["final_decision"],
        "publish_gate": gate,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def _final_output_path(context: PipelineContext, state: PipelineState) -> Path | None:
    if state.assembly is None or not state.assembly.output_path:
        return None
    return context.project.resolve(state.assembly.output_path)


def _gate_status(*, technical_passed: bool, creative_approved: bool, revision_requested: bool) -> str:
    if revision_requested:
        return "revision_requested"
    if technical_passed and creative_approved:
        return "publish_approved"
    if technical_passed:
        return "awaiting_human_approval"
    return "not_publishable"


def _technical_blockers(gate: dict[str, Any], *, policy: PublishReadinessPolicy) -> list[str]:
    blockers: list[str] = []
    if not gate.get("final_assembly_present"):
        blockers.append("Final assembly is missing.")
    if policy.require_rendered_assembly and not gate.get("final_output_exists"):
        blockers.append("Final output file is missing.")
    if not gate.get("automated_review_passed"):
        blockers.append("Automated review has not passed.")
    return blockers


def _policy_blockers(state: PipelineState, *, gate: dict[str, Any], policy: PublishReadinessPolicy) -> list[str]:
    blockers: list[str] = []
    if policy.require_media_ready and gate.get("media_preflight_ready") is not True:
        blockers.append("Media preflight readiness is required.")
    if policy.require_zero_warning_review:
        warning_count = _review_count(state, "warning")
        if warning_count:
            blockers.append(f"Zero-warning review required but automated review has {warning_count} warning(s).")
    if policy.require_template_ready and state.review is not None:
        status = str(state.review.metadata.get("template_readiness_status") or "unknown")
        if status != "ready":
            blockers.append(f"Template readiness policy requires ready status, got {status}.")
    if policy.require_real_voiceover and _voiceover_is_placeholder(state):
        blockers.append("Real voiceover is required.")
    if policy.require_real_media:
        placeholder_count = _placeholder_asset_count(state)
        if placeholder_count:
            blockers.append(f"Real media policy found {placeholder_count} placeholder asset(s).")
    if policy.require_visual_quality_review and not _visual_quality_approved(state):
        blockers.append("Visual quality review approval is required.")
    if policy.require_source_grounding:
        blockers.extend(_source_grounding_blockers(state))
    return blockers


def _readiness_checks(
    context: PipelineContext,
    state: PipelineState,
    *,
    gate: dict[str, Any],
    policy: PublishReadinessPolicy,
) -> tuple[dict[str, Any], ...]:
    warning_count = _review_count(state, "warning")
    placeholder_count = _placeholder_asset_count(state)
    template_status = str(state.review.metadata.get("template_readiness_status") or "unknown") if state.review else "unknown"
    reviewer_status = _quality_reviewer_status(state) or "not_configured"
    media_preflight = gate.get("media_preflight_ready")
    source_grounding = _source_grounding_status(state)
    return (
        _readiness_check(
            "final_assembly",
            "Final assembly plan exists",
            required=True,
            passed=bool(gate.get("final_assembly_present")),
            detail="Assembly stage produced an assembly plan." if gate.get("final_assembly_present") else "Run render and assembly.",
        ),
        _readiness_check(
            "final_output",
            "Final rendered output exists",
            required=policy.require_rendered_assembly,
            passed=bool(gate.get("final_output_exists")),
            detail=str(gate.get("final_output_path") or "No final output path."),
        ),
        _readiness_check(
            "automated_review",
            "Automated review passed",
            required=True,
            passed=bool(gate.get("automated_review_passed")),
            detail=str(gate.get("review_summary") or "No review summary."),
        ),
        _readiness_check(
            "human_approval",
            "Human publish approval recorded",
            required=policy.require_human_approval,
            passed=bool(gate.get("creative_approved")),
            detail=str(gate.get("human_decision") or "No human approval recorded."),
        ),
        _readiness_check(
            "zero_warning_review",
            "Zero-warning review",
            required=policy.require_zero_warning_review,
            passed=warning_count == 0,
            detail=f"{warning_count} warning(s).",
        ),
        _readiness_check(
            "media_preflight",
            "Media preflight ready",
            required=policy.require_media_ready,
            passed=media_preflight,
            detail="No media preflight report." if media_preflight is None else str(media_preflight).lower(),
        ),
        _readiness_check(
            "real_media",
            "Production media is not placeholder-only",
            required=policy.require_real_media,
            passed=placeholder_count == 0,
            detail=f"{placeholder_count} placeholder asset(s).",
        ),
        _readiness_check(
            "real_voiceover",
            "Real voiceover is present",
            required=policy.require_real_voiceover,
            passed=not _voiceover_is_placeholder(state),
            detail=(
                state.timing.voiceover.provider
                if state.timing is not None and state.timing.voiceover is not None and state.timing.voiceover.provider
                else "missing or placeholder"
            ),
        ),
        _readiness_check(
            "template_readiness",
            "Template readiness is ready",
            required=policy.require_template_ready,
            passed=template_status == "ready",
            detail=template_status,
        ),
        _readiness_check(
            "visual_quality",
            "Visual quality review approved",
            required=policy.require_visual_quality_review,
            passed=_visual_quality_approved(state),
            detail=(
                f"{len(state.visual_quality.decisions)} decision(s)."
                if state.visual_quality is not None
                else "No visual quality plan."
            ),
        ),
        _readiness_check(
            "quality_reviewer",
            "Quality Reviewer approved",
            required=policy.enforce_quality_reviewer,
            passed=reviewer_status == "approved",
            detail=reviewer_status,
        ),
        _readiness_check(
            "source_grounding",
            "Source-grounded research dossier",
            required=policy.require_source_grounding,
            passed=source_grounding["ready"],
            detail=source_grounding["detail"],
        ),
    )


def _readiness_check(id: str, label: str, *, required: bool, passed: bool | None, detail: str) -> dict[str, Any]:
    if passed is None:
        status = "missing" if required else "not_available"
    elif passed:
        status = "passed"
    elif required:
        status = "failed"
    else:
        status = "advisory"
    return {
        "id": id,
        "label": label,
        "required": required,
        "passed": passed,
        "status": status,
        "detail": detail,
    }


def _media_preflight_ready(context: PipelineContext) -> bool | None:
    path = context.cache.plan_artifact("media-source-report")
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return bool(data.get("ready"))


def _quality_reviewer_status(state: PipelineState) -> str | None:
    if state.review is None:
        return None
    status = str(state.review.metadata.get("quality_reviewer_status") or "").strip().lower()
    return status if status in {"approved", "revise", "blocked"} else None


def _quality_reviewer_reason(state: PipelineState) -> str | None:
    if state.review is None:
        return None
    reason = str(state.review.metadata.get("quality_reviewer_reason") or "").strip()
    return reason or None


def _final_decision(
    *,
    status: FinalPublishStatus,
    publishable: bool,
    reason: str,
    blockers: tuple[str, ...] | list[str],
    next_action: str,
    gate: dict[str, Any],
    reviewer_status: str | None,
    policy: PublishReadinessPolicy,
) -> dict[str, Any]:
    return {
        "status": status,
        "publishable": publishable,
        "reason": reason,
        "next_action": next_action,
        "blockers": tuple(blockers),
        "technical_passed": bool(gate.get("technical_passed")),
        "creative_approved": bool(gate.get("creative_approved")),
        "human_decision": gate.get("human_decision"),
        "quality_reviewer_status": reviewer_status,
        "policy": {
            "profile": policy.profile,
            "require_human_approval": policy.require_human_approval,
            "require_zero_warning_review": policy.require_zero_warning_review,
            "require_rendered_assembly": policy.require_rendered_assembly,
            "require_media_ready": policy.require_media_ready,
            "require_real_media": policy.require_real_media,
            "require_real_voiceover": policy.require_real_voiceover,
            "require_template_ready": policy.require_template_ready,
            "require_visual_quality_review": policy.require_visual_quality_review,
            "enforce_quality_reviewer": policy.enforce_quality_reviewer,
            "require_source_grounding": policy.require_source_grounding,
        },
    }


def _review_count(state: PipelineState, severity: str) -> int:
    if state.review is None:
        return 0
    return sum(1 for finding in state.review.findings if finding.severity == severity)


def _voiceover_is_placeholder(state: PipelineState) -> bool:
    if state.timing is None or state.timing.voiceover is None:
        return True
    voiceover = state.timing.voiceover
    return voiceover.metadata.get("placeholder") is True or voiceover.provider in {None, "fake", "placeholder"}


def _placeholder_asset_count(state: PipelineState) -> int:
    if state.assets is None:
        return 1
    return sum(1 for asset in state.assets.assets if asset.metadata.get("placeholder") is True)


def _visual_quality_approved(state: PipelineState) -> bool:
    if state.visual_quality is None:
        return False
    decisions = state.visual_quality.decisions
    if not decisions:
        return False
    selected = state.visual_quality.metadata.get("selected_asset_ids", {})
    selected_keys = set(selected) if isinstance(selected, dict) else set()
    selected_values = set(selected.values()) if isinstance(selected, dict) else set()
    for decision in decisions:
        if decision.status == "approved":
            continue
        if decision.asset_id in selected_values or decision.asset_id in selected_keys:
            continue
        return False
    return True


def _source_grounding_blockers(state: PipelineState) -> list[str]:
    status = _source_grounding_status(state)
    if status["ready"] is True:
        return []
    issues = status["issues"]
    if issues:
        return [f"Source-grounded research is required: {issue}." for issue in issues]
    return ["Source-grounded research is required."]


def _source_grounding_status(state: PipelineState) -> dict[str, Any]:
    if state.research is None:
        return {
            "ready": False,
            "detail": "No research dossier.",
            "issues": ("research dossier is missing",),
        }
    issues = research_validation_issues(state.research, required=True)
    if issues:
        return {
            "ready": False,
            "detail": "; ".join(issues),
            "issues": issues,
        }
    return {
        "ready": True,
        "detail": f"{len(state.research.sources)} source(s), {len(state.research.claims)} claim(s).",
        "issues": (),
    }


def _default_readiness_policy() -> PublishReadinessPolicy:
    return PublishReadinessPolicy(
        profile="publish",
        require_human_approval=True,
        require_zero_warning_review=False,
        require_rendered_assembly=True,
        require_media_ready=False,
        require_real_media=False,
        require_real_voiceover=False,
        require_template_ready=False,
        require_visual_quality_review=False,
        enforce_quality_reviewer=True,
    )
