from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from obify.pipeline.context import PipelineContext
from obify.pipeline.persistence import PipelineRehydrationError, load_state_from_plans
from obify.pipeline.state import PipelineState


ProofGateStatus = Literal["passed", "failed"]


REQUIRED_PROOF_PLAN_ARTIFACTS: tuple[str, ...] = (
    "production-brief.json",
    "script-plan.json",
    "timing-plan.json",
    "clip-plan.json",
    "continuity-plan.json",
    "asset-decision-plan.json",
    "template-usage-plan.json",
    "template-plan.json",
    "render-plan.json",
    "assembly-plan.json",
    "review-report.json",
)


@dataclass(frozen=True)
class ProofGateFinding:
    """One reason a proof video does or does not satisfy the milestone bar."""

    severity: Literal["info", "error"]
    message: str
    artifact: str | None = None
    fix_hint: str | None = None


@dataclass(frozen=True)
class ProofVideoGateReport:
    """Milestone-level proof verdict for one finished episode folder."""

    status: ProofGateStatus
    duration_sec: float | None
    final_output_path: str | None
    findings: tuple[ProofGateFinding, ...]
    metadata: dict[str, Any]

    @property
    def passed(self) -> bool:
        return self.status == "passed"


def evaluate_proof_video_gate(
    context: PipelineContext,
    *,
    min_duration_sec: float = 360.0,
    max_duration_sec: float = 600.0,
) -> ProofVideoGateReport:
    """Evaluate whether an episode satisfies the Gate 10 proof-video contract."""

    findings: list[ProofGateFinding] = []
    state: PipelineState | None = None
    missing_plans = _missing_required_plan_artifacts(context)
    for artifact in missing_plans:
        findings.append(
            ProofGateFinding(
                severity="error",
                artifact=f"cache/plans/{artifact}",
                message=f"Required proof artifact is missing: {artifact}.",
                fix_hint="Run or resume the production pipeline until all persisted plans exist.",
            )
        )

    try:
        state = load_state_from_plans(context)
    except PipelineRehydrationError as exc:
        findings.append(
            ProofGateFinding(
                severity="error",
                message=f"Persisted proof plans are not loadable: {exc}",
                fix_hint="Inspect cache/plans and rerun the failed stage that wrote the invalid plan.",
            )
        )

    duration_sec = _proof_duration_sec(state)
    if duration_sec is None:
        findings.append(
            ProofGateFinding(
                severity="error",
                artifact="cache/plans/timing-plan.json",
                message="Proof duration could not be determined from the timing plan.",
                fix_hint="Generate voiceover timing before validating the proof video.",
            )
        )
    elif duration_sec < min_duration_sec or duration_sec > max_duration_sec:
        findings.append(
            ProofGateFinding(
                severity="error",
                artifact="cache/plans/timing-plan.json",
                message=(
                    f"Proof duration is {duration_sec:.1f}s; expected "
                    f"{min_duration_sec:.0f}-{max_duration_sec:.0f}s."
                ),
                fix_hint="Use a real 6-10 minute proof episode, not a short technical pilot.",
            )
        )

    final_output_path = _final_output_path(context, state)
    if final_output_path is None:
        findings.append(
            ProofGateFinding(
                severity="error",
                artifact="cache/plans/assembly-plan.json",
                message="Final output path is missing from the assembly plan.",
                fix_hint="Run render and assembly before validating the proof video.",
            )
        )
    elif not final_output_path.exists() or final_output_path.stat().st_size <= 0:
        findings.append(
            ProofGateFinding(
                severity="error",
                artifact=context.project.relative_path(final_output_path),
                message=f"Final MP4 is missing or empty: {context.project.relative_path(final_output_path)}.",
                fix_hint="Run assembly until dist/final.mp4 is written.",
            )
        )

    _append_review_findings(findings, state)
    approval = _read_human_approval(context)
    if approval is None:
        findings.append(
            ProofGateFinding(
                severity="error",
                artifact="cache/reviews/human-approval.json",
                message="Human approval record is missing.",
                fix_hint="Watch the final MP4, then run obify approve with approve or approve_with_notes.",
            )
        )
    else:
        gate = approval.get("publish_gate") if isinstance(approval.get("publish_gate"), dict) else {}
        if not bool(gate.get("publishable")):
            findings.append(
                ProofGateFinding(
                    severity="error",
                    artifact="cache/reviews/human-approval.json",
                    message=f"Human approval is not publish-approved: {gate.get('status', 'unknown')}.",
                    fix_hint="Request revisions or approve only after automated and creative review pass.",
                )
            )

    error_count = sum(1 for finding in findings if finding.severity == "error")
    relative_final = context.project.relative_path(final_output_path) if final_output_path is not None else None
    return ProofVideoGateReport(
        status="failed" if error_count else "passed",
        duration_sec=duration_sec,
        final_output_path=relative_final,
        findings=tuple(findings),
        metadata={
            "required_plan_artifacts": REQUIRED_PROOF_PLAN_ARTIFACTS,
            "missing_plan_artifacts": missing_plans,
            "error_count": error_count,
            "min_duration_sec": min_duration_sec,
            "max_duration_sec": max_duration_sec,
            "approval_present": approval is not None,
        },
    )


def _missing_required_plan_artifacts(context: PipelineContext) -> tuple[str, ...]:
    return tuple(
        artifact for artifact in REQUIRED_PROOF_PLAN_ARTIFACTS if not (context.project.plans_dir / artifact).exists()
    )


def _proof_duration_sec(state: PipelineState | None) -> float | None:
    if state is None or state.timing is None:
        return None
    return float(state.timing.duration_sec)


def _final_output_path(context: PipelineContext, state: PipelineState | None) -> Path | None:
    if state is None or state.assembly is None or not state.assembly.output_path:
        return None
    return context.project.resolve(state.assembly.output_path)


def _append_review_findings(findings: list[ProofGateFinding], state: PipelineState | None) -> None:
    if state is None or state.review is None:
        findings.append(
            ProofGateFinding(
                severity="error",
                artifact="cache/plans/review-report.json",
                message="Automated review report is missing.",
                fix_hint="Run the review stage before validating the proof video.",
            )
        )
        return
    warning_count = sum(1 for finding in state.review.findings if finding.severity == "warning")
    error_count = sum(1 for finding in state.review.findings if finding.severity == "error")
    if not state.review.passed or warning_count or error_count:
        findings.append(
            ProofGateFinding(
                severity="error",
                artifact="cache/plans/review-report.json",
                message=(
                    "Automated review is not clean: "
                    f"passed={str(state.review.passed).lower()} "
                    f"warnings={warning_count} errors={error_count}."
                ),
                fix_hint="Fix review findings before asking for human proof approval.",
            )
        )


def _read_human_approval(context: PipelineContext) -> dict[str, Any] | None:
    path = context.cache.review_artifact("human-approval")
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))
