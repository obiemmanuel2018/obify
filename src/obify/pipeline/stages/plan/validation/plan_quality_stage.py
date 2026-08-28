from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from obify.domain import minimum_editorial_beats
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.quality.agent_compliance import (
    build_agent_compliance_report,
    write_agent_compliance_report,
)
from obify.quality.agent_latency import build_agent_latency_report, write_agent_latency_report
from obify.quality.plan_cost import build_plan_cost_report, write_plan_cost_report
from obify.quality.source_grounding import build_source_grounding_report
from obify.research.briefing import research_validation_issues


PlanQualityStatus = Literal["approved", "revise", "blocked"]


@dataclass(frozen=True)
class PlanQualityStage:
    """Persist a creator-visible quality readout for the planning checkpoint."""

    name: str = "plan_quality"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        compliance_report = build_agent_compliance_report(state)
        report = {
            **build_plan_quality_report(context, state),
            "agent_compliance_status": compliance_report["status"],
            "agent_compliance_audited_calls": compliance_report["audited_call_count"],
            "agent_compliance_risk_count": compliance_report[
                "accepted_with_instruction_risk_count"
            ],
        }
        cost_report = build_plan_cost_report(context, state)
        latency_report = build_agent_latency_report(context, state)
        context.manifests.write_json(context.cache.plan_artifact("plan-quality"), report)
        write_agent_compliance_report(context, compliance_report)
        write_plan_cost_report(context, cost_report)
        write_agent_latency_report(context, latency_report)
        return (
            state.with_artifact("plan_quality", report)
            .with_artifact("agent_compliance", compliance_report)
            .with_artifact("plan_cost", cost_report)
            .with_artifact("agent_latency", latency_report)
        )

def build_plan_quality_report(context: PipelineContext, state: PipelineState) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    episode = state.episode
    brief = state.production_brief
    editorial = state.editorial
    script = state.script
    scenes = state.scenes
    target_duration = _target_duration(context, state)
    script_duration = _script_duration_sec(state)
    source_grounding_report = build_source_grounding_report(state)
    script_quality_report = state.artifacts.get("script_quality") if isinstance(state.artifacts.get("script_quality"), dict) else {}
    narrative_review = (
        script_quality_report.get("narrative_review")
        if isinstance(script_quality_report.get("narrative_review"), dict)
        else {}
    )
    evidence_binder_report = state.artifacts.get("evidence_binder") if isinstance(state.artifacts.get("evidence_binder"), dict) else {}

    if brief is None:
        _finding(findings, "error", "producer", "Production brief is missing.", "Rerun `obify plan`.")
    elif _is_research_required(brief):
        issues = research_validation_issues(state.research, required=True) if state.research else ("research dossier is missing",)
        if issues:
            _finding(
                findings,
                "error",
                "research",
                f"Producer requested {brief.research_need} research, but the dossier is not source-grounded: {'; '.join(issues)}.",
                "Run the research flow or set research_need: none only for clearly non-factual videos.",
            )

    if editorial is None:
        _finding(findings, "error", "editorial", "Editorial plan is missing.", "Rerun `obify plan`.")
    else:
        _agent_diagnostic_findings(findings, "story_editor", editorial.metadata.get("agent_diagnostics"))
        min_beats = minimum_editorial_beats(target_duration)
        if len(editorial.beats) < min_beats:
            _finding(
                findings,
                "error",
                "editorial",
                f"Editorial plan has {len(editorial.beats)} beat(s); expected at least {min_beats} for this duration.",
                "Strengthen the Story Editor output before preparing media.",
            )
        weak_visuals = [beat.beat_id for beat in editorial.beats if not str(beat.metadata.get("visual_anchor") or "").strip()]
        if weak_visuals:
            _finding(
                findings,
                "warning",
                "editorial",
                f"{len(weak_visuals)} editorial beat(s) are missing visual anchors.",
                "Every beat should hand a concrete image, b-roll, map, document, or visual idea to downstream stages.",
            )

    if script is None:
        _finding(findings, "error", "script", "Script plan is missing.", "Rerun `obify plan`.")
    else:
        _agent_diagnostic_findings(findings, "scene_writer", script.metadata.get("agent_diagnostics"))
        if script.metadata.get("source") != "scene_writer_agent":
            _finding(
                findings,
                "warning",
                "script",
                "Script was produced by fallback logic instead of the Scene Writer agent.",
                "Check agent configuration and rerun planning after fixing the rejected output.",
            )
        _duration_findings(findings, target_duration=target_duration, script_duration=script_duration)
        _research_handoff_findings(findings, script, required=_is_research_required(brief))
        if len(script.segments) < _minimum_script_segments(target_duration):
            _finding(
                findings,
                "warning",
                "script",
                f"Script has {len(script.segments)} segment(s), which is thin for the target duration.",
                "Ask Scene Writer for more scene-level segments or longer narration.",
            )
        _script_quality_findings(findings, script_quality_report)

    if not scenes:
        _finding(findings, "error", "scene", "Scene plan is missing.", "Rerun `obify plan`.")
    else:
        single_beat_scenes = [scene.scene_id for scene in scenes if len(scene.beats) <= 1]
        if target_duration >= 180 and len(single_beat_scenes) == len(scenes):
            _finding(
                findings,
                "warning",
                "scene",
                "Every scene has only one visual beat.",
                "The plan may render as slow slides unless clip planning later creates richer visual rhythm.",
            )
    _source_grounding_findings(findings, source_grounding_report)
    _evidence_binder_findings(findings, evidence_binder_report)

    status: PlanQualityStatus = "approved"
    if any(item["severity"] == "error" for item in findings):
        status = "blocked"
    elif findings:
        status = "revise"
    return {
        "status": status,
        "summary": _summary_for_status(status),
        "episode_id": episode.episode_id if episode else context.episode_id,
        "title": episode.title if episode else context.episode_id,
        "target_duration_sec": target_duration,
        "script_duration_sec": script_duration,
        "duration_ratio": round(script_duration / target_duration, 3) if target_duration and script_duration else None,
        "editorial_beats": len(editorial.beats) if editorial else 0,
        "script_segments": len(script.segments) if script else 0,
        "scenes": len(scenes),
        "research_required": _is_research_required(brief),
        "research_sources": len(state.research.sources) if state.research else 0,
        "source_grounding_status": source_grounding_report.get("status"),
        "source_grounding_ready": source_grounding_report.get("ready"),
        "source_grounding_issue_count": source_grounding_report.get("issue_count"),
        "script_quality_status": script_quality_report.get("status"),
        "script_quality_score": script_quality_report.get("script_score"),
        "script_narrative_review_status": narrative_review.get("status", "not_enabled"),
        "script_narrative_review_reason": narrative_review.get("reason", ""),
        "evidence_binder_status": evidence_binder_report.get("status"),
        "evidence_binder_ready": evidence_binder_report.get("ready"),
        "evidence_bound_segments": evidence_binder_report.get("bound_segment_count"),
        "evidence_unbound_factual_segments": evidence_binder_report.get("unbound_factual_count"),
        "findings": findings,
        "next_action": _next_action(status),
    }


def _evidence_binder_findings(findings: list[dict[str, Any]], report: dict[str, Any]) -> None:
    status = str(report.get("status") or "").strip().lower()
    if status not in {"advisory", "blocked"}:
        return
    report_issues = report.get("issues") if isinstance(report.get("issues"), (list, tuple)) else []
    for item in report_issues[:5]:
        if not isinstance(item, dict):
            continue
        severity = "error" if str(item.get("severity") or "").strip().lower() == "error" else "warning"
        _finding(
            findings,
            severity,
            "evidence_binder",
            str(item.get("message") or "Evidence binder issue.").strip(),
            str(item.get("fix_hint") or "Inspect evidence-binder.json.").strip(),
        )


def _script_quality_findings(findings: list[dict[str, Any]], report: dict[str, Any]) -> None:
    status = str(report.get("status") or "").strip().lower()
    if status not in {"revise", "blocked"}:
        return
    severity = "error" if status == "blocked" else "warning"
    report_findings = report.get("findings") if isinstance(report.get("findings"), list) else []
    if report_findings:
        for item in report_findings[:5]:
            if not isinstance(item, dict):
                continue
            _finding(
                findings,
                severity,
                "script_quality",
                str(item.get("message") or "Script quality issue.").strip(),
                str(item.get("fix_hint") or "Rerun planning after improving the script.").strip(),
            )
        return
    _finding(
        findings,
        severity,
        "script_quality",
        f"Script quality gate returned {status}.",
        "Inspect script-quality.json and rerun planning after the script is improved.",
    )


def _research_handoff_findings(findings: list[dict[str, Any]], script, *, required: bool) -> None:
    if not required:
        return
    handoff = script.metadata.get("research_handoff") if isinstance(script.metadata, dict) else None
    if not isinstance(handoff, dict):
        _finding(
            findings,
            "warning",
            "research_handoff",
            "Script does not record the evidence packet used by Scene Writer.",
            "Rerun planning with research-enabled agents so the script records selected claims and sources.",
        )
        return
    if not handoff.get("selected_claim_ids") or not handoff.get("selected_source_ids"):
        _finding(
            findings,
            "warning",
            "research_handoff",
            "Scene Writer evidence packet did not include selected claims and sources.",
            "Normalize research and rerun planning so the script receives usable source-grounded evidence.",
        )


def _source_grounding_findings(findings: list[dict[str, Any]], report: dict[str, Any]) -> None:
    if not report.get("required"):
        return
    for issue in tuple(report.get("issues") or ())[:8]:
        if not isinstance(issue, dict):
            continue
        message = str(issue.get("message") or "Source-grounding handoff issue.").strip()
        if not message:
            continue
        severity = "warning" if str(issue.get("severity") or "").strip().lower() == "warning" else "error"
        if severity != "error" and issue.get("creator_action_required") is False:
            continue
        _finding(
            findings,
            severity,
            "source_grounding",
            message,
            str(issue.get("fix_hint") or "Obify will repair or soften unsupported factual language during planning."),
        )


def _agent_diagnostic_findings(findings: list[dict[str, Any]], role: str, diagnostics: Any) -> None:
    if not isinstance(diagnostics, (list, tuple)):
        return
    for item in diagnostics:
        if not isinstance(item, dict):
            continue
        reason = str(item.get("reason") or item.get("message") or "Agent output was rejected.").strip()
        status = str(item.get("status") or "").strip().lower()
        severity = "error" if status == "rejected" else "warning"
        _finding(
            findings,
            severity,
            role,
            f"{role} output was not accepted: {reason}",
            "Inspect the agent prompt, contract, and cached plan diagnostics before preparing media.",
        )


def _duration_findings(findings: list[dict[str, Any]], *, target_duration: float, script_duration: float) -> None:
    if target_duration <= 0 or script_duration <= 0:
        return
    ratio = script_duration / target_duration
    if ratio < 0.85:
        _finding(
            findings,
            "warning",
            "duration",
            f"Script is short for the requested duration ({script_duration:.1f}s planned vs {target_duration:.1f}s target).",
            "Ask Scene Writer to expand narration and scene beats before voiceover.",
        )
    elif ratio > 1.15:
        _finding(
            findings,
            "warning",
            "duration",
            f"Script is long for the requested duration ({script_duration:.1f}s planned vs {target_duration:.1f}s target).",
            "Ask Scene Writer to tighten narration before voiceover.",
        )


def _finding(
    findings: list[dict[str, Any]],
    severity: Literal["warning", "error"],
    category: str,
    message: str,
    fix_hint: str,
) -> None:
    findings.append(
        {
            "severity": severity,
            "category": category,
            "message": message,
            "fix_hint": fix_hint,
        }
    )


def _target_duration(context: PipelineContext, state: PipelineState) -> float:
    if state.episode and state.episode.target_duration_sec:
        return float(state.episode.target_duration_sec)
    if state.production_brief and state.production_brief.target_duration_sec:
        return float(state.production_brief.target_duration_sec)
    value = context.settings.get("target_duration_sec")
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            return float(value)
        except ValueError:
            return 0.0
    return 0.0


def _script_duration_sec(state: PipelineState) -> float:
    if state.script is None:
        return 0.0
    return round(sum(float(segment.estimated_duration_sec or 0.0) for segment in state.script.segments), 2)


def _minimum_script_segments(target_duration: float) -> int:
    if target_duration <= 0:
        return 2
    return max(3, min(12, round(target_duration / 90)))


def _is_research_required(brief) -> bool:
    return bool(brief and brief.research_need and brief.research_need != "none")


def _summary_for_status(status: PlanQualityStatus) -> str:
    if status == "approved":
        return "Plan is ready for prepare."
    if status == "revise":
        return "Plan is usable but should be strengthened before media generation."
    return "Plan has blocking issues; fix these before prepare."


def _next_action(status: PlanQualityStatus) -> str:
    if status == "approved":
        return "Run `obify prepare <episode>`."
    if status == "revise":
        return "You can run `obify prepare <episode>` now, or rerun `obify plan <episode>` if you want to improve the warnings first."
    return "Fix blocking plan findings before running `obify prepare <episode>`."
