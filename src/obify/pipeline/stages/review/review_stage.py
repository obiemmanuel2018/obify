from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from obify.agents import (
    AgentContractError,
    AgentInput,
    AgentRegistry,
    agent_failure_diagnostic,
    validated_intent,
)
from obify.domain import ReviewFinding, ReviewReport
from obify.pipeline.context import PipelineContext
from obify.pipeline.stage_activity import emit_file_written, emit_stage_activity
from obify.pipeline.stage_cache import STAGE_INPUT_ATTRS, state_attrs_stage_cache_fingerprint
from obify.pipeline.state import PipelineState
from obify.pipeline.strategy_handoff import (
    episode_strategy_from_state,
    episode_strategy_payload,
)
from obify.quality.market_creative_review import (
    market_creative_review_findings,
    market_creative_review_summary,
)
from obify.quality.opportunity_release import (
    build_opportunity_release_report,
    opportunity_release_findings,
)
from obify.quality.packaging_promise import (
    build_packaging_to_promise_report,
    packaging_to_promise_findings,
)
from obify.quality.promise_review import build_promise_review, promise_review_findings
from obify.quality.strategy_review import (
    strategy_quality_from_state_artifacts,
    strategy_quality_review_findings,
)
from obify.intelligence.strategy.strategy_quality import strategy_quality_payload
from obify.quality.source_grounding import (
    build_source_grounding_report,
    source_grounding_findings,
)
from obify.research import research_briefing


@dataclass(frozen=True)
class ReviewStage:
    """Create a publishability review report from typed pipeline state."""

    agents: AgentRegistry | None = None
    enforce_quality_reviewer: bool = False
    name: str = "review"

    def cache_fingerprint(self, context: PipelineContext, state: PipelineState) -> str | None:
        reviewer = self.agents.get("quality_reviewer") if self.agents is not None else None
        return state_attrs_stage_cache_fingerprint(
            context,
            state,
            stage_name=self.name,
            input_attrs=STAGE_INPUT_ATTRS[self.name],
            extra={
                "quality_reviewer": getattr(reviewer, "name", None),
                "enforce_quality_reviewer": self.enforce_quality_reviewer,
            },
        )

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        emit_stage_activity(
            context,
            stage=self.name,
            action="checking source grounding",
            subject=context.episode_id,
            prefix="Review",
        )
        source_grounding_report = build_source_grounding_report(state)
        source_grounding_path = context.cache.review_artifact("source-grounding")
        context.manifests.write_json(source_grounding_path, source_grounding_report)
        emit_file_written(context, stage=self.name, kind="log", path=source_grounding_path)
        promise_review = build_promise_review(state)
        packaging_promise = build_packaging_to_promise_report(state)
        packaging_promise_path = context.cache.review_artifact(
            "packaging-to-promise-validation"
        )
        context.manifests.write_json(packaging_promise_path, packaging_promise)
        emit_file_written(
            context, stage=self.name, kind="log", path=packaging_promise_path
        )
        opportunity_release = build_opportunity_release_report(state)
        opportunity_release_path = context.cache.review_artifact(
            "opportunity-release-gate"
        )
        context.manifests.write_json(opportunity_release_path, opportunity_release)
        emit_file_written(
            context, stage=self.name, kind="log", path=opportunity_release_path
        )
        market_creative_review = market_creative_review_summary(state)
        strategy_quality = strategy_quality_from_state_artifacts(state.artifacts)
        if strategy_quality is not None:
            strategy_quality_path = context.cache.review_artifact("strategy-quality")
            context.manifests.write_json(
                strategy_quality_path,
                strategy_quality_payload(strategy_quality),
            )
            emit_file_written(context, stage=self.name, kind="log", path=strategy_quality_path)
        else:
            strategy_quality_path = None
        base_findings = (
            *_findings(state, source_grounding_report),
            *promise_review_findings(promise_review),
            *packaging_to_promise_findings(packaging_promise),
            *opportunity_release_findings(opportunity_release),
            *market_creative_review_findings(state),
            *strategy_quality_review_findings(strategy_quality),
        )
        emit_stage_activity(
            context,
            stage=self.name,
            action="checking deterministic findings",
            subject=f"{len(base_findings)} finding(s)",
            detail=f"source_grounding={source_grounding_report.get('status') or 'unknown'}",
            prefix="Review",
        )
        agent_review = self._agent_review(
            context=context,
            state=state,
            deterministic_findings=base_findings,
            source_grounding_report=source_grounding_report,
        )
        findings = (*base_findings, *agent_review["findings"])
        agent_blocks = agent_review["status"] == "blocked" or (
            self.enforce_quality_reviewer and agent_review["status"] == "revise"
        )
        passed = not any(finding.severity == "error" for finding in findings) and not agent_blocks
        emit_stage_activity(
            context,
            stage=self.name,
            action="completed publish review",
            subject="passed" if passed else "needs attention",
            detail=f"errors={sum(1 for finding in findings if finding.severity == 'error')} warnings={sum(1 for finding in findings if finding.severity == 'warning')}",
            status="done" if passed else "failed",
            prefix="Review",
        )
        report = ReviewReport(
            passed=passed,
            findings=findings,
            summary=_summary(passed, findings),
            metadata={
                "stage": self.name,
                "finding_count": str(len(findings)),
                "error_count": str(sum(1 for finding in findings if finding.severity == "error")),
                "warning_count": str(
                    sum(1 for finding in findings if finding.severity == "warning")
                ),
                "source_grounding_path": context.project.relative_path(source_grounding_path),
                "source_grounding_status": str(source_grounding_report.get("status") or "unknown"),
                "source_grounding_ready": str(bool(source_grounding_report.get("ready"))).lower(),
                "source_grounding_issue_count": str(source_grounding_report.get("issue_count", 0)),
                "promise_review_status": str(promise_review.get("status") or "unknown"),
                "promise_review_summary": str(promise_review.get("summary") or ""),
                "promise_review_checks": promise_review.get("checks", {}),
                "packaging_promise_status": str(
                    packaging_promise.get("status") or "unknown"
                ),
                "packaging_promise_ready": str(
                    bool(packaging_promise.get("ready"))
                ).lower(),
                "packaging_promise_score": str(
                    packaging_promise.get("score", 0)
                ),
                "packaging_promise_issue_count": str(
                    packaging_promise.get("issue_count", 0)
                ),
                "packaging_promise_path": context.project.relative_path(
                    packaging_promise_path
                ),
                "opportunity_release_status": str(
                    opportunity_release.get("status") or "unknown"
                ),
                "opportunity_release_ready": str(
                    bool(opportunity_release.get("ready"))
                ).lower(),
                "opportunity_release_score": str(
                    opportunity_release.get("score", 0)
                ),
                "opportunity_release_issue_count": str(
                    opportunity_release.get("issue_count", 0)
                ),
                "opportunity_release_path": context.project.relative_path(
                    opportunity_release_path
                ),
                "strategy_opportunity_id": str(promise_review.get("strategy_opportunity_id") or ""),
                "strategy_alignment_checks": promise_review.get("strategy_checks", {}),
                "market_creative_status": str(
                    market_creative_review.get("status") or ""
                ),
                "market_strategy_id": str(
                    market_creative_review.get("strategy_id") or ""
                ),
                "market_decision_id": str(
                    market_creative_review.get("market_decision_id") or ""
                ),
                "market_no_copying_required": str(
                    bool(market_creative_review.get("no_copying_required"))
                ).lower(),
                "strategy_quality_status": strategy_quality.status
                if strategy_quality
                else "not_configured",
                "strategy_quality_path": (
                    context.project.relative_path(strategy_quality_path)
                    if strategy_quality_path is not None
                    else ""
                ),
                "strategy_quality_warning_count": str(
                    sum(item.severity == "warning" for item in strategy_quality.findings)
                    if strategy_quality
                    else 0
                ),
                "quality_reviewer_used": str(agent_review["used"]).lower(),
                "quality_reviewer_enforced": str(self.enforce_quality_reviewer).lower(),
                "quality_reviewer_status": str(agent_review["status"] or "not_configured"),
                "quality_reviewer_reason": str(agent_review["reason"] or ""),
                "quality_reviewer_scores": agent_review["scores"],
                "quality_reviewer_strengths": agent_review["strengths"],
                "quality_reviewer_recommendations": agent_review["recommendations"],
                "quality_reviewer_media_input_count": str(agent_review["media_input_count"]),
                **(
                    {"agent_diagnostics": agent_review["diagnostics"]}
                    if agent_review["diagnostics"]
                    else {}
                ),
            },
        )
        return state.with_review(report)

    def _agent_review(
        self,
        *,
        context: PipelineContext,
        state: PipelineState,
        deterministic_findings: tuple[ReviewFinding, ...],
        source_grounding_report: dict,
    ) -> dict:
        reviewer_context = _quality_reviewer_context(
            context, state, deterministic_findings, source_grounding_report
        )
        empty = {
            "used": False,
            "status": None,
            "reason": None,
            "scores": {},
            "strengths": (),
            "recommendations": (),
            "findings": (),
            "diagnostics": (),
            "media_input_count": reviewer_context["media_input_count"],
        }
        if self.agents is None or self.agents.get("quality_reviewer") is None:
            return empty
        result = self.agents.run(
            AgentInput(
                role="quality_reviewer",
                task="Review the whole Obify production for creative quality and publishability.",
                context=reviewer_context,
                constraints=(
                    "do not repeat deterministic findings unless the creative impact matters",
                    "use status approved only when the video is publishable without creative revision",
                    "use revise for creative improvements that should happen before publishing",
                    "use blocked only for serious publishability failures",
                    "return findings with valid severities and categories",
                ),
            )
        )
        try:
            intent = validated_intent(
                result, role="quality_reviewer", required_keys=("status", "reason")
            )
            return {
                **_agent_review_from_intent(intent),
                "media_input_count": reviewer_context["media_input_count"],
            }
        except AgentContractError as exc:
            diagnostic = agent_failure_diagnostic(
                result,
                role="quality_reviewer",
                source="quality_reviewer_agent",
                error=exc,
                stage=self.name,
                fallback="deterministic review only",
            )
            return {**empty, "used": True, "diagnostics": (diagnostic,)}


def _findings(
    state: PipelineState,
    source_grounding_report: dict,
) -> list[ReviewFinding]:
    findings: list[ReviewFinding] = []
    _check_required_plans(state, findings)
    _check_source_grounding(state, source_grounding_report, findings)
    _check_voiceover(state, findings)
    _check_timing_coverage(state, findings)
    _check_clip_coverage(state, findings)
    _check_asset_decisions(state, findings)
    _check_assets(state, findings)
    _check_continuity(state, findings)
    _check_visual_quality(state, findings)
    _check_render_jobs(state, findings)
    _check_assembly(state, findings)
    return findings


def _quality_reviewer_context(
    context: PipelineContext,
    state: PipelineState,
    deterministic_findings: tuple[ReviewFinding, ...],
    source_grounding_report: dict,
) -> dict:
    media_inputs = _review_media_inputs(context, state)
    return {
        "episode_strategy": episode_strategy_payload(episode_strategy_from_state(state)),
        "episode": {
            "episode_id": state.episode.episode_id if state.episode else None,
            "title": state.episode.title if state.episode else None,
            "tone": state.episode.tone if state.episode else None,
            "production_mode": state.episode.production_mode if state.episode else None,
        },
        "scene_count": len(state.scenes),
        "scenes": tuple(
            {
                "scene_id": scene.scene_id,
                "title": scene.title,
                "role": scene.role,
                "duration_sec": scene.actual_duration_sec,
            }
            for scene in state.scenes
        ),
        "timing": {
            "duration_sec": state.timing.duration_sec if state.timing else None,
            "cue_count": len(state.timing.cues) if state.timing else 0,
            "voiceover_provider": state.timing.voiceover.provider
            if state.timing and state.timing.voiceover
            else None,
        },
        "assets": {
            "request_count": len(state.assets.requests) if state.assets else 0,
            "asset_count": len(state.assets.assets) if state.assets else 0,
            "placeholder_count": sum(
                1 for asset in state.assets.assets if asset.metadata.get("placeholder")
            )
            if state.assets
            else 0,
        },
        "asset_decisions": state.asset_decisions.metadata if state.asset_decisions else {},
        "research": research_briefing(state.research),
        "source_grounding": {
            "status": source_grounding_report.get("status"),
            "ready": source_grounding_report.get("ready"),
            "required": source_grounding_report.get("required"),
            "issue_count": source_grounding_report.get("issue_count"),
            "issues": source_grounding_report.get("issues"),
        },
        "visual_quality": state.visual_quality.metadata if state.visual_quality else {},
        "render": {
            "job_count": len(state.render.jobs) if state.render else 0,
            "statuses": tuple(job.status for job in state.render.jobs) if state.render else (),
        },
        "assembly": {
            "output_path": state.assembly.output_path if state.assembly else None,
            "audio_mix_status": state.assembly.metadata.get("audio_mix_status")
            if state.assembly
            else None,
            "audio_mean_volume_db": state.assembly.metadata.get("audio_mean_volume_db")
            if state.assembly
            else None,
            "audio_max_volume_db": state.assembly.metadata.get("audio_max_volume_db")
            if state.assembly
            else None,
        },
        "media_input_count": len(media_inputs),
        "media_inputs": media_inputs,
        "deterministic_findings": tuple(
            {
                "severity": finding.severity,
                "category": finding.category,
                "message": finding.message,
                "fix_hint": finding.fix_hint,
                "scene_id": finding.scene_id,
                "artifact_id": finding.artifact_id,
            }
            for finding in deterministic_findings[:25]
        ),
    }


def _review_media_inputs(context: PipelineContext, state: PipelineState) -> tuple[dict, ...]:
    inputs: list[dict] = []
    if state.assembly and state.assembly.output_path:
        inputs.append(
            _media_input_summary(
                context,
                state.assembly.output_path,
                kind="final_video",
                metadata={
                    "audio_path": state.assembly.audio_path,
                    "subtitle_path": state.assembly.subtitle_path,
                    "audio_mix_status": state.assembly.metadata.get("audio_mix_status"),
                },
            )
        )
    if state.render:
        for job in state.render.jobs:
            inputs.append(
                _media_input_summary(
                    context,
                    job.output_path,
                    kind="rendered_segment",
                    metadata={
                        "job_id": job.job_id,
                        "scene_id": job.scene_id,
                        "renderer": job.renderer,
                        "status": job.status,
                        "duration_sec": job.duration_sec,
                    },
                )
            )
    if state.assets:
        for asset in state.assets.assets:
            if asset.kind not in {"image", "video", "voiceover", "music", "sfx", "subtitle"}:
                continue
            inputs.append(
                _media_input_summary(
                    context,
                    asset.path,
                    kind="asset",
                    metadata={
                        "asset_id": asset.asset_id,
                        "asset_kind": asset.kind,
                        "scene_id": asset.scene_id,
                        "beat_id": asset.beat_id,
                        "status": asset.status,
                        "duration_sec": asset.duration_sec,
                        "width": asset.width,
                        "height": asset.height,
                    },
                )
            )
    return tuple(inputs[:30])


def _media_input_summary(
    context: PipelineContext, path_value: str, *, kind: str, metadata: dict
) -> dict:
    absolute_path = _resolve_media_path(context.project.root, path_value)
    return {
        "kind": kind,
        "path": _display_media_path(context.project.root, absolute_path),
        "exists": absolute_path.exists(),
        "size_bytes": absolute_path.stat().st_size
        if absolute_path.exists() and absolute_path.is_file()
        else None,
        **{key: value for key, value in metadata.items() if value is not None},
    }


def _resolve_media_path(project_root: Path, path_value: str) -> Path:
    path = Path(path_value)
    return path if path.is_absolute() else project_root / path


def _display_media_path(project_root: Path, path: Path) -> str:
    try:
        return path.relative_to(project_root).as_posix()
    except ValueError:
        return path.as_posix()


def _agent_review_from_intent(intent: dict) -> dict:
    status = _quality_status(intent.get("status"))
    reason = _string_or_none(intent.get("reason")) or "Quality reviewer did not provide a reason."
    findings = list(_quality_findings_from_intent(intent.get("findings")))
    if status in {"revise", "blocked"} and not any(
        finding.category == "publishability" for finding in findings
    ):
        findings.append(
            ReviewFinding(
                severity="error" if status == "blocked" else "warning",
                category="publishability",
                message=f"Quality reviewer status is {status}: {reason}",
                fix_hint="Address the quality reviewer recommendation before final approval.",
            )
        )
    return {
        "used": True,
        "status": status,
        "reason": reason,
        "scores": {
            key: value
            for key in ("story_score", "visual_score", "audio_score", "publishability_score")
            if isinstance((value := intent.get(key)), (int, float))
        },
        "strengths": _string_tuple(intent.get("strengths")),
        "recommendations": _string_tuple(intent.get("recommendations")),
        "findings": tuple(findings),
        "diagnostics": (),
    }


def _quality_findings_from_intent(value) -> tuple[ReviewFinding, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    findings: list[ReviewFinding] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        severity = _severity(item.get("severity"))
        category = _category(item.get("category"))
        message = _string_or_none(item.get("message"))
        if severity is None or category is None or message is None:
            continue
        findings.append(
            ReviewFinding(
                severity=severity,
                category=category,
                message=message,
                fix_hint=_string_or_none(item.get("fix_hint")),
                scene_id=_string_or_none(item.get("scene_id")),
                artifact_id=_string_or_none(item.get("artifact_id")),
            )
        )
    return tuple(findings)


def _quality_status(value) -> str:
    status = str(value or "").strip().lower()
    if status not in {"approved", "revise", "blocked"}:
        raise AgentContractError("quality_reviewer status must be approved, revise, or blocked.")
    return status


def _severity(value) -> str | None:
    severity = str(value or "").strip().lower()
    return severity if severity in {"info", "warning", "error"} else None


def _category(value) -> str | None:
    category = str(value or "").strip().lower()
    return (
        category
        if category in {"editorial", "timing", "visual", "audio", "render", "publishability"}
        else None
    )


def _check_required_plans(state: PipelineState, findings: list[ReviewFinding]) -> None:
    required = (
        ("episode", state.episode, "editorial"),
        ("editorial", state.editorial, "editorial"),
        ("script", state.script, "editorial"),
        ("timing", state.timing, "timing"),
        ("clips", state.clips, "visual"),
        ("asset_decisions", state.asset_decisions, "visual"),
        ("assets", state.assets, "visual"),
        ("continuity", state.continuity, "visual"),
        ("render", state.render, "render"),
        ("assembly", state.assembly, "publishability"),
    )
    for name, value, category in required:
        if value is None:
            findings.append(
                ReviewFinding(
                    severity="error",
                    category=category,
                    message=f"Missing required {name} plan.",
                    fix_hint=f"Run the {name} pipeline stage before review.",
                )
            )
    if not state.scenes:
        findings.append(
            ReviewFinding(
                severity="error",
                category="editorial",
                message="No scenes were planned.",
                fix_hint="Run editorial/script/scene stages before review.",
            )
        )


def _check_source_grounding(
    state: PipelineState, report: dict, findings: list[ReviewFinding]
) -> None:
    del state
    findings.extend(source_grounding_findings(report))


def _check_voiceover(state: PipelineState, findings: list[ReviewFinding]) -> None:
    if state.timing is None or state.timing.voiceover is None:
        return
    voiceover = state.timing.voiceover
    if voiceover.metadata.get("placeholder") is True:
        findings.append(
            ReviewFinding(
                severity="warning",
                category="audio",
                artifact_id=voiceover.asset_id,
                message="Voiceover is a placeholder.",
                fix_hint="Generate a real voiceover before approving a production pilot.",
            )
        )


def _check_timing_coverage(state: PipelineState, findings: list[ReviewFinding]) -> None:
    if state.timing is None:
        return
    if not state.timing.cues:
        findings.append(
            ReviewFinding(
                severity="error",
                category="timing",
                message="Timing plan has no voiceover-backed cues.",
                fix_hint="Run timing after voiceover alignment.",
            )
        )
        return
    cues = tuple(sorted(state.timing.cues, key=lambda cue: cue.start_sec))
    if cues[0].start_sec > 0.25:
        findings.append(
            ReviewFinding(
                severity="warning",
                category="timing",
                message="Timing cues do not start near the beginning of the voiceover.",
                fix_hint="Inspect voiceover alignment and timing cues.",
            )
        )
    if state.timing.duration_sec and abs(cues[-1].end_sec - state.timing.duration_sec) > 0.5:
        findings.append(
            ReviewFinding(
                severity="warning",
                category="timing",
                message="Timing cues do not cover the full voiceover duration.",
                fix_hint="Regenerate or repair timing so visual planning covers the whole narration.",
            )
        )
    for previous, current in zip(cues, cues[1:], strict=False):
        if current.start_sec < previous.end_sec - 0.05:
            findings.append(
                ReviewFinding(
                    severity="error",
                    category="timing",
                    scene_id=current.scene_id,
                    artifact_id=current.cue_id,
                    message="Timing cues overlap.",
                    fix_hint="Repair timing cue boundaries before rendering.",
                )
            )
        elif current.start_sec - previous.end_sec > 0.5:
            findings.append(
                ReviewFinding(
                    severity="warning",
                    category="timing",
                    scene_id=current.scene_id,
                    artifact_id=current.cue_id,
                    message="Timing cues contain a gap.",
                    fix_hint="Inspect whether the gap is intentional silence or a timing error.",
                )
            )
    scene_ids = {scene.scene_id for scene in state.scenes}
    cue_scene_ids = {cue.scene_id for cue in cues}
    missing = tuple(sorted(scene_ids - cue_scene_ids))
    if missing:
        findings.append(
            ReviewFinding(
                severity="error",
                category="timing",
                message=f"Scene(s) missing timing cues: {', '.join(missing)}.",
                fix_hint="Run timing after the final scene plan is available.",
            )
        )


def _check_clip_coverage(state: PipelineState, findings: list[ReviewFinding]) -> None:
    if state.clips is None:
        return
    if not state.clips.clips:
        findings.append(
            ReviewFinding(
                severity="error",
                category="visual",
                message="Clip plan has no visual clips.",
                fix_hint="Run clip planning after timing.",
            )
        )
        return
    if state.timing is not None and state.timing.duration_sec:
        first_start = min(clip.start_sec for clip in state.clips.clips)
        last_end = max(clip.end_sec for clip in state.clips.clips)
        if first_start > 0.25 or abs(last_end - state.timing.duration_sec) > 0.75:
            findings.append(
                ReviewFinding(
                    severity="warning",
                    category="visual",
                    message="Clip plan does not cover the full voiceover timeline.",
                    fix_hint="Repair clip planning so every narration span has a visual clip.",
                )
            )
    for clip in state.clips.clips:
        if clip.end_sec <= clip.start_sec:
            findings.append(
                ReviewFinding(
                    severity="error",
                    category="visual",
                    scene_id=clip.scene_id,
                    artifact_id=clip.clip_id,
                    message="Clip has invalid timing.",
                    fix_hint="Repair clip start/end timing.",
                )
            )
        if not clip.visual_brief:
            findings.append(
                ReviewFinding(
                    severity="warning",
                    category="visual",
                    scene_id=clip.scene_id,
                    artifact_id=clip.clip_id,
                    message="Clip is missing a visual brief.",
                    fix_hint="Rerun clip planning or visual direction.",
                )
            )
    if state.assets is not None:
        visual_request_clip_ids = {
            str(request.metadata.get("clip_id"))
            for request in state.assets.requests
            if request.kind in {"image", "video"} and request.metadata.get("clip_id")
        }
        planned_clip_ids = {clip.clip_id for clip in state.clips.clips}
        missing_requests = tuple(sorted(planned_clip_ids - visual_request_clip_ids))
        if missing_requests:
            findings.append(
                ReviewFinding(
                    severity="warning",
                    category="visual",
                    message=f"Clip(s) do not have visual asset requests: {', '.join(missing_requests)}.",
                    fix_hint="Run visual planning from the clip plan.",
                )
            )


def _check_asset_decisions(state: PipelineState, findings: list[ReviewFinding]) -> None:
    if state.assets is None or state.asset_decisions is None:
        return
    request_ids = {request.request_id for request in state.assets.requests}
    decision_by_request = {
        decision.request_id: decision for decision in state.asset_decisions.decisions
    }
    missing = tuple(sorted(request_ids - set(decision_by_request)))
    if missing:
        findings.append(
            ReviewFinding(
                severity="error",
                category="visual",
                message=f"Asset request(s) missing decisions: {', '.join(missing)}.",
                fix_hint="Run asset decision planning before asset generation.",
            )
        )
    for decision in decision_by_request.values():
        if decision.kind == "blocked":
            findings.append(
                ReviewFinding(
                    severity="error",
                    category="visual" if decision.asset_kind in {"image", "video"} else "audio",
                    scene_id=decision.scene_id,
                    artifact_id=decision.request_id,
                    message=f"Asset decision is blocked: {decision.reason}",
                    fix_hint="Resolve the blocked asset decision before publishing.",
                )
            )
    estimated_cost = state.asset_decisions.metadata.get("estimated_paid_cost", 0)
    if isinstance(estimated_cost, (int, float)) and estimated_cost > 0:
        findings.append(
            ReviewFinding(
                severity="info",
                category="publishability",
                message=f"Estimated paid generation cost: {estimated_cost}.",
                fix_hint="Confirm cost before executing paid generation.",
            )
        )


def _check_assets(state: PipelineState, findings: list[ReviewFinding]) -> None:
    if state.assets is None:
        return
    resolved_ids = {asset.asset_id for asset in state.assets.assets}
    for request in state.assets.requests:
        if request.required and request.request_id not in resolved_ids:
            findings.append(
                ReviewFinding(
                    severity="error",
                    category="visual" if request.kind in {"image", "video"} else "audio",
                    scene_id=request.scene_id,
                    artifact_id=request.request_id,
                    message=f"Required {request.kind} asset was requested but not resolved.",
                    fix_hint="Run the asset generation stage.",
                )
            )
    for asset in state.assets.assets:
        if asset.metadata.get("placeholder"):
            findings.append(
                ReviewFinding(
                    severity="warning",
                    category="visual" if asset.kind in {"image", "video"} else "audio",
                    scene_id=asset.scene_id,
                    artifact_id=asset.asset_id,
                    message=f"{asset.kind} asset is a placeholder.",
                    fix_hint="Replace placeholder assets with production media before publishing.",
                )
            )


def _check_continuity(state: PipelineState, findings: list[ReviewFinding]) -> None:
    if state.continuity is None:
        return
    review = state.continuity.metadata.get("review")
    if isinstance(review, dict):
        soft_without_refs = review.get("soft_lock_without_reference_ids") or ()
        if soft_without_refs:
            findings.append(
                ReviewFinding(
                    severity="warning",
                    category="visual",
                    message=f"Soft-lock character(s) lack ready references: {', '.join(soft_without_refs)}.",
                    fix_hint="Generate references for recurring characters when visual continuity matters.",
                )
            )
    if state.assets is not None:
        visual_character_requests = [
            request
            for request in state.assets.requests
            if request.kind in {"image", "video"}
            and (
                request.metadata.get("character_ids") or request.metadata.get("visible_characters")
            )
        ]
        bound_request_ids = {binding.request_id for binding in state.continuity.bindings}
        missing = tuple(
            request.request_id
            for request in visual_character_requests
            if request.request_id not in bound_request_ids
        )
        if missing:
            findings.append(
                ReviewFinding(
                    severity="error",
                    category="visual",
                    message=f"Character visual request(s) missing continuity binding: {', '.join(missing)}.",
                    fix_hint="Run continuity before asset generation.",
                )
            )


def _check_visual_quality(state: PipelineState, findings: list[ReviewFinding]) -> None:
    if state.visual_quality is None:
        return
    selected_roots = _selected_visual_quality_roots(state)
    for decision in state.visual_quality.decisions:
        if decision.status == "approved":
            continue
        root_id = str(
            decision.metadata.get("root_request_id") or decision.asset_id.split("--repair-", 1)[0]
        )
        if root_id in selected_roots:
            continue
        enforced = state.visual_quality.metadata.get("enforced") is True
        severity = "error" if enforced and decision.status in {"blocked", "retry"} else "warning"
        findings.append(
            ReviewFinding(
                severity=severity,
                category="visual",
                artifact_id=decision.asset_id,
                message=f"Visual quality {decision.status}: {decision.reason}",
                fix_hint=decision.repair_prompt
                or "Review the visual against its brief before publishing.",
            )
        )


def _selected_visual_quality_roots(state: PipelineState) -> set[str]:
    if state.visual_quality is None:
        return set()
    selected = state.visual_quality.metadata.get("selected_asset_ids", {})
    if not isinstance(selected, dict):
        return set()
    approved_ids = {
        decision.asset_id
        for decision in state.visual_quality.decisions
        if decision.status == "approved"
    }
    return {str(root_id) for root_id, asset_id in selected.items() if str(asset_id) in approved_ids}


def _check_render_jobs(state: PipelineState, findings: list[ReviewFinding]) -> None:
    if state.render is None:
        return
    if not state.render.jobs:
        findings.append(
            ReviewFinding(
                severity="error",
                category="render",
                message="Render plan has no jobs.",
                fix_hint="Run render planning after scenes and assets are ready.",
            )
        )
    for job in state.render.jobs:
        if job.status == "failed":
            findings.append(
                ReviewFinding(
                    severity="error",
                    category="render",
                    scene_id=job.scene_id,
                    artifact_id=job.job_id,
                    message=f"Render job {job.job_id} failed.",
                    fix_hint="Inspect renderer configuration and rerun render stage.",
                )
            )
        elif job.status == "blocked":
            findings.append(
                ReviewFinding(
                    severity="error",
                    category="render",
                    scene_id=job.scene_id,
                    artifact_id=job.job_id,
                    message=f"Render job {job.job_id} is blocked.",
                    fix_hint="Enable the requested renderer or rerun render planning with an allowed fallback.",
                )
            )
        elif job.status != "rendered":
            findings.append(
                ReviewFinding(
                    severity="warning",
                    category="render",
                    scene_id=job.scene_id,
                    artifact_id=job.job_id,
                    message=f"Render job {job.job_id} has status {job.status!r}.",
                    fix_hint="Execute render jobs before final publish.",
                )
            )


def _check_assembly(state: PipelineState, findings: list[ReviewFinding]) -> None:
    if state.assembly is None:
        return
    if not state.assembly.segment_paths:
        findings.append(
            ReviewFinding(
                severity="error",
                category="publishability",
                message="Assembly plan has no segment paths.",
                fix_hint="Run render and assembly stages after segment jobs are ready.",
            )
        )
    if not state.assembly.output_path:
        findings.append(
            ReviewFinding(
                severity="error",
                category="publishability",
                message="Assembly plan has no final output path.",
                fix_hint="Set an output path for final assembly.",
            )
        )
    if state.assembly.metadata.get("audio_mix_status") == "failed":
        findings.append(
            ReviewFinding(
                severity="error",
                category="audio",
                message="Final audio mix failed.",
                fix_hint="Inspect cache/reviews/audio-mix.json and rerun the audio mix stage.",
            )
        )
    elif state.assembly.metadata.get("audio_mix_status") == "skipped":
        findings.append(
            ReviewFinding(
                severity="warning",
                category="audio",
                message="Final audio mix was skipped.",
                fix_hint="Confirm voiceover/music/SFX files exist and contain audio, then rerun render or audio mix.",
            )
        )
    elif state.assembly.metadata.get("audio_mix_status") == "mixed":
        _check_audio_mix_measurements(state, findings)
    elif "audio_mix_status" not in state.assembly.metadata:
        findings.append(
            ReviewFinding(
                severity="warning",
                category="audio",
                message="Final audio mix has not been reviewed.",
                fix_hint="Run audio mix before final approval.",
            )
        )
    if state.assembly.metadata.get("final_output_status") not in {None, "assembled"}:
        findings.append(
            ReviewFinding(
                severity="warning",
                category="publishability",
                message=f"Final assembly status is {state.assembly.metadata.get('final_output_status')!r}.",
                fix_hint="Execute assembly and confirm the final MP4 exists before approval.",
            )
        )
    if state.timing is not None and state.render is not None and state.render.jobs:
        rendered_duration = sum(job.duration_sec or 0.0 for job in state.render.jobs)
        if state.timing.duration_sec and abs(rendered_duration - state.timing.duration_sec) > 1.0:
            findings.append(
                ReviewFinding(
                    severity="warning",
                    category="render",
                    message="Rendered segment duration drifts from voiceover timing.",
                    fix_hint="Inspect render job durations against timing-plan.json.",
                )
            )


def _check_audio_mix_measurements(state: PipelineState, findings: list[ReviewFinding]) -> None:
    if state.assembly is None:
        return
    metadata = state.assembly.metadata
    mean_volume = metadata.get("audio_mean_volume_db")
    max_volume = metadata.get("audio_max_volume_db")
    if not isinstance(mean_volume, (int, float)) or not isinstance(max_volume, (int, float)):
        findings.append(
            ReviewFinding(
                severity="warning",
                category="audio",
                message="Final audio mix has no measurable loudness report.",
                fix_hint="Rerun audio mix with FFmpeg volumedetect available.",
            )
        )
        return
    if mean_volume < -28.0:
        findings.append(
            ReviewFinding(
                severity="warning",
                category="audio",
                message=f"Final audio mix is likely too quiet ({mean_volume:.1f} dB mean).",
                fix_hint="Raise voice/music mix or rerun audio normalization before publishing.",
            )
        )
    elif mean_volume > -10.0:
        findings.append(
            ReviewFinding(
                severity="warning",
                category="audio",
                message=f"Final audio mix is likely too hot ({mean_volume:.1f} dB mean).",
                fix_hint="Lower voice/music mix or rerun audio normalization before publishing.",
            )
        )
    if max_volume > -0.1:
        findings.append(
            ReviewFinding(
                severity="warning",
                category="audio",
                message=f"Final audio mix peaks too close to clipping ({max_volume:.1f} dB max).",
                fix_hint="Rerun audio mix with more headroom before publishing.",
            )
        )


def _summary(passed: bool, findings: tuple[ReviewFinding, ...]) -> str:
    errors = sum(1 for finding in findings if finding.severity == "error")
    warnings = sum(1 for finding in findings if finding.severity == "warning")
    if passed:
        return f"Review passed with {warnings} warning(s)."
    return f"Review failed with {errors} error(s) and {warnings} warning(s)."


def _string_or_none(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _string_tuple(value) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()
