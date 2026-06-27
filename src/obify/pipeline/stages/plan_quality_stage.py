from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.quality.source_grounding import build_source_grounding_report
from obify.research import research_validation_issues


PlanQualityStatus = Literal["approved", "revise", "blocked"]


@dataclass(frozen=True)
class PlanQualityStage:
    """Persist a creator-visible quality readout for the planning checkpoint."""

    name: str = "plan_quality"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        report = build_plan_quality_report(context, state)
        context.manifests.write_json(context.cache.plan_artifact("plan-quality"), report)
        return state.with_artifact("plan_quality", report)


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
        min_beats = _minimum_editorial_beats(target_duration)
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
                "Every beat should hand a concrete image, b-roll, map, document, or template idea to downstream stages.",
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
        if len(script.segments) < _minimum_script_segments(target_duration):
            _finding(
                findings,
                "warning",
                "script",
                f"Script has {len(script.segments)} segment(s), which is thin for the target duration.",
                "Ask Scene Writer for more scene-level segments or longer narration.",
            )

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
        scenes_without_tags = [scene.scene_id for scene in scenes if not scene.desired_template_tags]
        if scenes_without_tags:
            _finding(
                findings,
                "warning",
                "template",
                f"{len(scenes_without_tags)} scene(s) have no template tags.",
                "Scene Writer should provide template_tags so Creative Director can route templates confidently.",
            )

    _source_grounding_findings(findings, source_grounding_report)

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
        "findings": findings,
        "next_action": _next_action(status),
    }


def _source_grounding_findings(findings: list[dict[str, Any]], report: dict[str, Any]) -> None:
    if not report.get("required"):
        return
    for issue in tuple(report.get("issues") or ())[:8]:
        if not isinstance(issue, dict):
            continue
        message = str(issue.get("message") or "Source-grounding handoff issue.").strip()
        if not message:
            continue
        _finding(
            findings,
            "error",
            "source_grounding",
            message,
            str(issue.get("fix_hint") or "Rerun planning with normalized research evidence."),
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


def _minimum_editorial_beats(target_duration: float) -> int:
    if target_duration <= 0:
        return 2
    return max(3, min(10, round(target_duration / 75)))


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
        return "Review cache/plans/plan-quality.json, adjust input/settings/prompts, then rerun `obify plan <episode>`."
    return "Fix blocking plan findings before running `obify prepare <episode>`."
