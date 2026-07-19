from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from obify.pipeline.context import PipelineContext
from obify.pipeline.persistence import PipelineStatePersistence
from obify.pipeline.state import PipelineState


STANDARD_PRODUCTION_STAGE_ORDER: tuple[str, ...] = (
    "production_brief",
    "retention",
    "editorial",
    "script",
    "script_quality",
    "scene",
    "evidence_binder",
    "upload_package",
    "preproduction_checkpoint",
    "preproduction_approval",
    "voiceover_direction",
    "voiceover",
    "timing",
    "clip_planning",
    "visual",
    "character_reference",
    "continuity",
    "sound",
    "asset_decisions",
    "assets",
    "visual_quality",
    "visual_repair",
    "render",
    "assembly",
    "audio_mix",
    "subtitles",
    "review",
)

RESUME_STAGE_OPTION_FLAGS: dict[str, tuple[str, ...]] = {
    "render": ("--execute-render",),
    "assembly": ("--require-rendered-assembly",),
}


@dataclass(frozen=True)
class PipelineResumeDryRun:
    """Decision about what v2 resume would execute next."""

    completed_stages: tuple[str, ...]
    next_stage: str | None
    remaining_stages: tuple[str, ...]

    @property
    def complete(self) -> bool:
        return self.next_stage is None


@dataclass(frozen=True)
class PipelineResumeStepResult:
    """Result of executing exactly one v2 resume stage."""

    stage_name: str | None
    state: PipelineState
    dry_run: PipelineResumeDryRun
    executed: bool


@dataclass(frozen=True)
class PipelineResumeRunResult:
    """Result of a guarded multi-step v2 resume run."""

    state: PipelineState
    executed_stages: tuple[str, ...]
    dry_run: PipelineResumeDryRun
    stop_reason: str

    @property
    def complete(self) -> bool:
        return self.dry_run.complete


def plan_resume_dry_run(
    state: PipelineState,
    *,
    stage_order: tuple[str, ...] = STANDARD_PRODUCTION_STAGE_ORDER,
) -> PipelineResumeDryRun:
    """Plan the next resumable stage from typed state without executing it."""

    completed: list[str] = []
    next_stage: str | None = None
    for stage_name in stage_order:
        if _stage_is_complete(state, stage_name):
            completed.append(stage_name)
            continue
        next_stage = stage_name
        break
    if next_stage is None:
        return PipelineResumeDryRun(
            completed_stages=tuple(completed),
            next_stage=None,
            remaining_stages=(),
        )
    next_index = stage_order.index(next_stage)
    return PipelineResumeDryRun(
        completed_stages=tuple(completed),
        next_stage=next_stage,
        remaining_stages=stage_order[next_index:],
    )


def resume_option_flags_for_stage(stage_name: str | None) -> tuple[str, ...]:
    """Return extra CLI flags needed to resume a specific next stage safely."""

    if stage_name is None:
        return ()
    return RESUME_STAGE_OPTION_FLAGS.get(stage_name, ())


def execute_resume_next_stage(
    context: PipelineContext,
    state: PipelineState,
    *,
    stages_by_name: dict[str, object],
    persist_state: bool = True,
) -> PipelineResumeStepResult:
    """Execute exactly one next resumable stage and persist the result."""

    dry_run = plan_resume_dry_run(state)
    if dry_run.next_stage is None:
        return PipelineResumeStepResult(stage_name=None, state=state, dry_run=dry_run, executed=False)

    stage = stages_by_name.get(dry_run.next_stage)
    if stage is None or not hasattr(stage, "run"):
        raise ValueError(f"No executable v2 stage registered for {dry_run.next_stage!r}.")

    updated = stage.run(context, state)  # type: ignore[attr-defined]
    PipelineStatePersistence(enabled=persist_state).persist(context, updated, stage_name=dry_run.next_stage)
    return PipelineResumeStepResult(stage_name=dry_run.next_stage, state=updated, dry_run=dry_run, executed=True)


def execute_resume_until_stop(
    context: PipelineContext,
    state: PipelineState,
    *,
    stages_by_name: dict[str, object],
    max_steps: int,
    persist_state: bool = True,
) -> PipelineResumeRunResult:
    """Execute resumable stages until complete, blocked, or max_steps is reached."""

    if max_steps < 1:
        raise ValueError("max_steps must be at least 1.")

    current = state
    executed: list[str] = []
    dry_run = plan_resume_dry_run(current)
    if dry_run.complete:
        return PipelineResumeRunResult(
            state=current,
            executed_stages=(),
            dry_run=dry_run,
            stop_reason="complete",
        )

    for _ in range(max_steps):
        before = plan_resume_dry_run(current)
        step = execute_resume_next_stage(
            context,
            current,
            stages_by_name=stages_by_name,
            persist_state=persist_state,
        )
        if not step.executed or step.stage_name is None:
            dry_run = plan_resume_dry_run(step.state)
            return PipelineResumeRunResult(
                state=step.state,
                executed_stages=tuple(executed),
                dry_run=dry_run,
                stop_reason="complete" if dry_run.complete else "not_executed",
            )
        executed.append(step.stage_name)
        current = step.state
        dry_run = plan_resume_dry_run(current)
        if dry_run.complete:
            return PipelineResumeRunResult(
                state=current,
                executed_stages=tuple(executed),
                dry_run=dry_run,
                stop_reason="complete",
            )
        if dry_run.next_stage == before.next_stage:
            return PipelineResumeRunResult(
                state=current,
                executed_stages=tuple(executed),
                dry_run=dry_run,
                stop_reason="no_progress",
            )

    return PipelineResumeRunResult(
        state=current,
        executed_stages=tuple(executed),
        dry_run=plan_resume_dry_run(current),
        stop_reason="max_steps",
    )


def _stage_is_complete(state: PipelineState, stage_name: str) -> bool:
    checks: dict[str, Callable[[PipelineState], bool]] = {
        "production_brief": lambda item: item.production_brief is not None,
        "retention": lambda item: item.retention is not None,
        "editorial": lambda item: item.episode is not None and item.editorial is not None,
        "script": lambda item: item.script is not None,
        "script_quality": _script_quality_is_complete,
        "scene": lambda item: bool(item.scenes),
        "evidence_binder": _evidence_binder_is_complete,
        "upload_package": lambda item: item.publish_package is not None,
        "preproduction_checkpoint": lambda item: "preproduction_checkpoint" in item.artifacts,
        "preproduction_approval": _preproduction_approval_is_complete,
        "voiceover_direction": lambda item: item.voiceover_chunks is not None,
        "voiceover": lambda item: item.timing is not None and item.timing.voiceover is not None,
        "timing": lambda item: item.timing is not None and bool(item.timing.cues),
        "clip_planning": lambda item: item.clips is not None and bool(item.clips.clips),
        "visual": _has_visual_requests,
        "character_reference": lambda item: "character_reference" in item.artifacts,
        "continuity": lambda item: item.continuity is not None,
        "sound": _has_sound_requests,
        "asset_decisions": _has_asset_decisions,
        "assets": _has_resolved_assets,
        "visual_quality": lambda item: item.visual_quality is not None,
        "visual_repair": lambda item: _visual_repair_is_complete(item),
        "render": lambda item: item.render is not None and bool(item.render.jobs),
        "assembly": lambda item: item.assembly is not None,
        "audio_mix": lambda item: item.assembly is not None and "audio_mix_status" in item.assembly.metadata,
        "subtitles": lambda item: item.assembly is not None and "subtitle_status" in item.assembly.metadata,
        "review": lambda item: item.review is not None,
    }
    if stage_name not in checks:
        raise ValueError(f"Unsupported v2 resume stage {stage_name!r}.")
    return checks[stage_name](state)


def _has_visual_requests(state: PipelineState) -> bool:
    return state.assets is not None and any(
        request.metadata.get("stage") == "visual" for request in state.assets.requests
    )


def _script_quality_is_complete(state: PipelineState) -> bool:
    if state.script is None:
        return False
    if "script_quality" in state.artifacts:
        return True
    if state.script.metadata.get("script_quality_status"):
        return True
    return bool(state.scenes)


def _evidence_binder_is_complete(state: PipelineState) -> bool:
    if not state.scenes:
        return False
    if "evidence_binder" in state.artifacts:
        return True
    return state.voiceover_chunks is not None or state.timing is not None


def _preproduction_approval_is_complete(state: PipelineState) -> bool:
    checkpoint = state.artifacts.get("preproduction_checkpoint")
    if not isinstance(checkpoint, dict):
        return False
    if checkpoint.get("approval_required") is not True:
        return True
    decision = state.artifacts.get("preproduction_approval")
    return (
        isinstance(decision, dict)
        and decision.get("decision") == "approved"
        and decision.get("approved") is True
        and decision.get("checkpoint_fingerprint") == checkpoint.get("fingerprint")
    )


def _has_sound_requests(state: PipelineState) -> bool:
    return state.assets is not None and any(
        request.metadata.get("stage") == "sound" for request in state.assets.requests
    )


def _has_asset_decisions(state: PipelineState) -> bool:
    if state.assets is None or state.asset_decisions is None:
        return False
    request_ids = {request.request_id for request in state.assets.requests}
    decision_ids = {decision.request_id for decision in state.asset_decisions.decisions}
    return request_ids.issubset(decision_ids)


def _has_resolved_assets(state: PipelineState) -> bool:
    if state.assets is None or not state.assets.requests:
        return False
    requested_ids = {request.request_id for request in state.assets.requests}
    resolved_ids = {asset.asset_id for asset in state.assets.assets}
    return requested_ids.issubset(resolved_ids)


def _visual_repair_is_complete(state: PipelineState) -> bool:
    if state.visual_quality is None:
        return False
    return "repair_attempt_count" in state.visual_quality.metadata
