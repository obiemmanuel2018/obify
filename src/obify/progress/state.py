from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field, replace
import time
from typing import Any

from obify.progress.events import ProgressEvent, ProgressRunContext, ProgressStageSnapshot


@dataclass(frozen=True)
class RecentProgressEvent:
    event_type: str
    message: str
    stage: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RenderProgressState:
    current_job_id: str | None = None
    current_renderer: str | None = None
    current_output_path: str | None = None
    completed_jobs: int = 0
    failed_jobs: int = 0
    queued_jobs: int = 0


@dataclass(frozen=True)
class AssetProgressState:
    current_request_id: str | None = None
    current_kind: str | None = None
    current_action: str | None = None
    current_output_path: str | None = None
    current_scene_id: str | None = None
    current_clip_id: str | None = None
    provider: str | None = None
    completed_requests: int = 0
    skipped_requests: int = 0
    failed_requests: int = 0
    total_requests: int = 0


@dataclass(frozen=True)
class FileProgressState:
    project_path: str | None = None
    log_path: str | None = None
    output_path: str | None = None
    handoff_path: str | None = None


@dataclass(frozen=True)
class StageActivityState:
    stage: str | None = None
    action: str | None = None
    subject: str | None = None
    progress: str | None = None
    detail: str | None = None
    status: str | None = None


@dataclass(frozen=True)
class ProductionProgressState:
    run: ProgressRunContext | None = None
    command: str | None = None
    started_at: float | None = None
    finished_at: float | None = None
    current_stage: str | None = None
    stages: dict[str, ProgressStageSnapshot] = field(default_factory=dict)
    assets: AssetProgressState = field(default_factory=AssetProgressState)
    render: RenderProgressState = field(default_factory=RenderProgressState)
    files: FileProgressState = field(default_factory=FileProgressState)
    activity: StageActivityState = field(default_factory=StageActivityState)
    recent_events: tuple[RecentProgressEvent, ...] = ()
    finished: bool = False
    failed: bool = False


class ProgressStateStore:
    """Mutable event consumer that keeps a dashboard-friendly progress snapshot."""

    def __init__(self, *, max_recent_events: int = 80) -> None:
        self._state = ProductionProgressState()
        self._recent: deque[RecentProgressEvent] = deque(maxlen=max_recent_events)

    @property
    def state(self) -> ProductionProgressState:
        return replace(self._state, recent_events=tuple(self._recent))

    def apply(self, event: ProgressEvent) -> ProductionProgressState:
        if _should_append_recent(event):
            self._append_recent(event)
        if event.run is not None:
            self._state = replace(self._state, run=event.run, command=event.run.command)
        elif event.command is not None:
            self._state = replace(self._state, command=event.command)

        if event.event_type == "run_started":
            self._state = replace(self._state, started_at=event.created_at, finished_at=None)

        if event.stage_snapshot is not None:
            self._apply_stage_snapshot(event)

        if event.event_type == "run_finished":
            self._state = replace(self._state, finished=True, finished_at=event.created_at)
        elif event.event_type == "stage_failed":
            self._state = replace(self._state, failed=True)
        elif event.event_type.startswith("asset_request_"):
            self._apply_asset_event(event)
        elif event.event_type.startswith("render_job_"):
            self._apply_render_event(event)
        elif event.event_type == "file_written":
            self._apply_file_event(event)
        elif event.event_type == "stage_message":
            self._apply_stage_message(event)
        return self.state

    def _apply_stage_snapshot(self, event: ProgressEvent) -> None:
        snapshot = event.stage_snapshot
        if snapshot is None:
            return
        previous = self._state.stages.get(snapshot.name)
        if previous is not None:
            snapshot = _merge_stage_snapshot(previous, snapshot)
        stages = {**self._state.stages, snapshot.name: snapshot}
        current_stage = snapshot.name if snapshot.status == "running" else self._state.current_stage
        activity = self._state.activity
        if snapshot.status == "running" and activity.stage != snapshot.name:
            activity = StageActivityState()
        self._state = replace(
            self._state,
            stages=stages,
            current_stage=current_stage,
            activity=activity,
        )

    def _apply_asset_event(self, event: ProgressEvent) -> None:
        metadata = event.metadata
        current = self._state.assets
        total = _int_or_current(metadata.get("total"), current.total_requests)
        base = replace(
            current,
            current_request_id=_str_or_none(metadata.get("request_id")),
            current_kind=_str_or_none(metadata.get("kind")),
            current_action=_str_or_none(metadata.get("action")),
            current_output_path=_str_or_none(metadata.get("output_path")),
            current_scene_id=_str_or_none(metadata.get("scene_id")),
            current_clip_id=_str_or_none(metadata.get("clip_id")),
            provider=_str_or_none(metadata.get("provider")),
            total_requests=total,
        )
        if event.event_type == "asset_request_finished":
            base = replace(base, completed_requests=current.completed_requests + 1)
        elif event.event_type == "asset_request_skipped":
            base = replace(base, skipped_requests=current.skipped_requests + 1)
        elif event.event_type == "asset_request_failed":
            base = replace(base, failed_requests=current.failed_requests + 1)
        self._state = replace(self._state, assets=base)

    def _apply_render_event(self, event: ProgressEvent) -> None:
        metadata = event.metadata
        current = self._state.render
        next_state = current
        if event.event_type == "render_job_queued":
            next_state = replace(current, queued_jobs=current.queued_jobs + 1)
        elif event.event_type == "render_job_started":
            next_state = replace(
                current,
                current_job_id=_str_or_none(metadata.get("job_id")),
                current_renderer=_str_or_none(metadata.get("renderer")),
                current_output_path=_str_or_none(metadata.get("output_path")),
            )
        elif event.event_type == "render_job_finished":
            next_state = replace(
                current,
                completed_jobs=current.completed_jobs + 1,
                current_output_path=_str_or_none(metadata.get("output_path")) or current.current_output_path,
            )
        elif event.event_type == "render_job_failed":
            next_state = replace(current, failed_jobs=current.failed_jobs + 1)
        self._state = replace(self._state, render=next_state)

    def _apply_file_event(self, event: ProgressEvent) -> None:
        metadata = event.metadata
        current = self._state.files
        kind = _str_or_none(metadata.get("kind"))
        path = _str_or_none(metadata.get("path"))
        if kind is None or path is None:
            return
        updates: dict[str, str] = {}
        if kind == "project":
            updates["project_path"] = path
        elif kind == "log":
            updates["log_path"] = path
        elif kind == "output":
            updates["output_path"] = path
        elif kind == "handoff":
            updates["handoff_path"] = path
        self._state = replace(self._state, files=replace(current, **updates))

    def _apply_stage_message(self, event: ProgressEvent) -> None:
        metadata = event.metadata
        stage = event.stage or _str_or_none(metadata.get("stage")) or self._state.current_stage
        activity = StageActivityState(
            stage=stage,
            action=_str_or_none(metadata.get("action")),
            subject=_str_or_none(metadata.get("subject")),
            progress=_str_or_none(metadata.get("progress")),
            detail=_str_or_none(metadata.get("detail")),
            status=_str_or_none(metadata.get("status")),
        )
        self._state = replace(
            self._state,
            current_stage=stage or self._state.current_stage,
            activity=activity,
        )

    def _append_recent(self, event: ProgressEvent) -> None:
        self._recent.append(
            RecentProgressEvent(
                event_type=event.event_type,
                message=event.message,
                stage=event.stage,
                metadata=dict(event.metadata),
            )
        )


def elapsed_seconds(state: ProductionProgressState) -> float | None:
    if state.started_at is None:
        return None
    return max(0.0, (state.finished_at or time.time()) - state.started_at)


def _str_or_none(value: object) -> str | None:
    if isinstance(value, str) and value:
        return value
    return None


def _int_or_current(value: object, current: int) -> int:
    try:
        parsed = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return current
    return parsed if parsed >= 0 else current


def _merge_stage_snapshot(previous: ProgressStageSnapshot, current: ProgressStageSnapshot) -> ProgressStageSnapshot:
    """Preserve stable stage identity fields when finish events omit them."""

    return replace(
        current,
        index=current.index if current.index is not None else previous.index,
        total=current.total if current.total is not None else previous.total,
        detail=current.detail if current.detail is not None else previous.detail,
        metadata={**previous.metadata, **current.metadata},
    )


def _should_append_recent(event: ProgressEvent) -> bool:
    if event.event_type == "render_job_queued":
        return False
    return True
