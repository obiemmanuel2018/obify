from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from obify.quality.source_grounding import build_source_grounding_report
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
    "asset-plan.json",
    "visual-quality-plan.json",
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
    _append_voiceover_timing_findings(findings, state)
    _append_visual_media_findings(findings, state)
    _append_visual_quality_findings(findings, state)
    _append_audio_mix_findings(findings, state)
    source_grounding = _source_grounding_summary(state)
    _append_source_grounding_findings(findings, source_grounding)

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
    media_summary = _media_summary(state)
    visual_quality = _visual_quality_summary(state)
    audio_mix = _audio_mix_summary(state)
    voiceover = _voiceover_summary(state)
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
            "voiceover": voiceover,
            "media": media_summary,
            "visual_quality": visual_quality,
            "audio_mix": audio_mix,
            "source_grounding": source_grounding,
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


def _append_voiceover_timing_findings(findings: list[ProofGateFinding], state: PipelineState | None) -> None:
    voiceover = state.timing.voiceover if state is not None and state.timing is not None else None
    if state is None or state.timing is None or voiceover is None:
        findings.append(
            ProofGateFinding(
                severity="error",
                artifact="cache/plans/timing-plan.json",
                message="Proof timing is not backed by generated voiceover.",
                fix_hint="Generate voiceover first, then derive timing from the voiceover alignment.",
            )
        )
        return
    if state.timing.source != "voiceover" or not state.timing.cues:
        findings.append(
            ProofGateFinding(
                severity="error",
                artifact="cache/plans/timing-plan.json",
                message="Proof timing must come from voiceover cues.",
                fix_hint="Rerun timing after voiceover generation so clips follow narration.",
            )
        )
    if voiceover.metadata.get("placeholder") is True or voiceover.provider in {None, "fake", "placeholder"}:
        findings.append(
            ProofGateFinding(
                severity="error",
                artifact="cache/plans/timing-plan.json",
                message="Proof voiceover is missing or placeholder.",
                fix_hint="Generate real narration before validating a publish proof.",
            )
        )


def _append_visual_media_findings(findings: list[ProofGateFinding], state: PipelineState | None) -> None:
    summary = _media_summary(state)
    if summary["visual_asset_count"] <= 0:
        findings.append(
            ProofGateFinding(
                severity="error",
                artifact="cache/plans/asset-plan.json",
                message="Proof has no resolved visual image/video assets.",
                fix_hint="Generate or import visuals before rendering the proof video.",
            )
        )
    if summary["placeholder_visual_asset_count"] > 0:
        findings.append(
            ProofGateFinding(
                severity="error",
                artifact="cache/plans/asset-plan.json",
                message=f"Proof uses {summary['placeholder_visual_asset_count']} placeholder visual asset(s).",
                fix_hint="Replace placeholders with generated, imported, or approved reusable visuals.",
            )
        )


def _append_visual_quality_findings(findings: list[ProofGateFinding], state: PipelineState | None) -> None:
    summary = _visual_quality_summary(state)
    if not summary["present"]:
        findings.append(
            ProofGateFinding(
                severity="error",
                artifact="cache/plans/visual-quality-plan.json",
                message="Proof visual quality review is missing.",
                fix_hint="Run visual quality review before creator approval.",
            )
        )
        return
    if summary["decision_count"] <= 0:
        findings.append(
            ProofGateFinding(
                severity="error",
                artifact="cache/plans/visual-quality-plan.json",
                message="Proof visual quality review has no decisions.",
                fix_hint="Review generated/imported visuals before proof approval.",
            )
        )
    if summary["unapproved_count"] > 0:
        findings.append(
            ProofGateFinding(
                severity="error",
                artifact="cache/plans/visual-quality-plan.json",
                message=f"Proof has {summary['unapproved_count']} visual quality decision(s) not approved.",
                fix_hint="Repair, replace, or approve the affected visuals before proof approval.",
            )
        )


def _append_audio_mix_findings(findings: list[ProofGateFinding], state: PipelineState | None) -> None:
    summary = _audio_mix_summary(state)
    if summary["status"] != "mixed":
        findings.append(
            ProofGateFinding(
                severity="error",
                artifact="cache/reviews/audio-mix.json",
                message=f"Proof audio mix is not finalized: {summary['status']}.",
                fix_hint="Run audio mix so voiceover, music, and SFX are owned by one final mix.",
            )
        )


def _append_source_grounding_findings(findings: list[ProofGateFinding], summary: dict[str, Any]) -> None:
    if not summary["required"] or summary["ready"]:
        return
    for issue in summary["issues"] or ("Source-grounding proof is not ready.",):
        findings.append(
            ProofGateFinding(
                severity="error",
                artifact="cache/reviews/source-grounding.json",
                message=f"Proof source grounding failed: {issue}",
                fix_hint="Normalize research and keep source_ids or claim_ids through editorial, script, scene, and visual stages.",
            )
        )


def _read_human_approval(context: PipelineContext) -> dict[str, Any] | None:
    path = context.cache.review_artifact("human-approval")
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _voiceover_summary(state: PipelineState | None) -> dict[str, Any]:
    voiceover = state.timing.voiceover if state is not None and state.timing is not None else None
    if state is None or state.timing is None or voiceover is None:
        return {"present": False, "source": None, "provider": None, "cue_count": 0, "placeholder": True}
    return {
        "present": True,
        "source": state.timing.source,
        "provider": voiceover.provider,
        "cue_count": len(state.timing.cues),
        "placeholder": voiceover.metadata.get("placeholder") is True
        or voiceover.provider in {None, "fake", "placeholder"},
    }


def _media_summary(state: PipelineState | None) -> dict[str, Any]:
    visual_assets = tuple(
        asset
        for asset in (state.assets.assets if state is not None and state.assets is not None else ())
        if asset.kind in {"image", "video"}
        and asset.metadata.get("publish_thumbnail") is not True
    )
    placeholder_count = sum(1 for asset in visual_assets if asset.metadata.get("placeholder") is True)
    imported_count = sum(1 for asset in visual_assets if asset.metadata.get("imported") is True)
    cached_count = sum(1 for asset in visual_assets if asset.metadata.get("cached") is True)
    generated_count = sum(
        1
        for asset in visual_assets
        if asset.metadata.get("placeholder") is not True
        and asset.metadata.get("imported") is not True
        and asset.metadata.get("cached") is not True
    )
    return {
        "visual_asset_count": len(visual_assets),
        "placeholder_visual_asset_count": placeholder_count,
        "imported_visual_asset_count": imported_count,
        "cached_visual_asset_count": cached_count,
        "generated_visual_asset_count": generated_count,
        "real_visual_asset_count": len(visual_assets) - placeholder_count,
    }


def _visual_quality_summary(state: PipelineState | None) -> dict[str, Any]:
    if state is None or state.visual_quality is None:
        return {"present": False, "decision_count": 0, "approved_count": 0, "unapproved_count": 0}
    decisions = state.visual_quality.decisions
    approved_count = sum(1 for decision in decisions if decision.status == "approved")
    return {
        "present": True,
        "decision_count": len(decisions),
        "approved_count": approved_count,
        "unapproved_count": len(decisions) - approved_count,
        "reviewer": state.visual_quality.metadata.get("reviewer"),
    }


def _audio_mix_summary(state: PipelineState | None) -> dict[str, Any]:
    if state is None or state.assembly is None:
        return {"status": "missing"}
    return {
        "status": state.assembly.metadata.get("audio_mix_status") or "missing",
        "target_lufs": state.assembly.metadata.get("audio_target_lufs"),
        "mean_volume_db": state.assembly.metadata.get("audio_mean_volume_db"),
        "max_volume_db": state.assembly.metadata.get("audio_max_volume_db"),
    }


def _source_grounding_summary(state: PipelineState | None) -> dict[str, Any]:
    if state is None:
        return {"required": False, "ready": True, "status": "not_required", "issues": ()}
    report = build_source_grounding_report(state)
    if not report.get("required"):
        return {
            "required": False,
            "ready": True,
            "status": report.get("status"),
            "issue_count": report.get("issue_count", 0),
            "issues": (),
        }
    return {
        "required": True,
        "ready": bool(report.get("ready")),
        "status": report.get("status"),
        "issue_count": report.get("issue_count", 0),
        "issues": tuple(
            str(issue.get("message") or issue.get("code") or issue)
            for issue in report.get("issues", ())
            if isinstance(issue, dict)
        ),
    }
