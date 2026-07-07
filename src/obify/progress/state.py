from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field, replace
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
class FileProgressState:
    project_path: str | None = None
    log_path: str | None = None
    output_path: str | None = None
    handoff_path: str | None = None


@dataclass(frozen=True)
class ProductionProgressState:
    run: ProgressRunContext | None = None
    command: str | None = None
    current_stage: str | None = None
    stages: dict[str, ProgressStageSnapshot] = field(default_factory=dict)
    render: RenderProgressState = field(default_factory=RenderProgressState)
    files: FileProgressState = field(default_factory=FileProgressState)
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

        if event.stage_snapshot is not None:
            self._apply_stage_snapshot(event)

        if event.event_type == "run_finished":
            self._state = replace(self._state, finished=True)
        elif event.event_type == "stage_failed":
            self._state = replace(self._state, failed=True)
        elif event.event_type.startswith("render_job_"):
            self._apply_render_event(event)
        elif event.event_type == "file_written":
            self._apply_file_event(event)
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
        self._state = replace(
            self._state,
            stages=stages,
            current_stage=current_stage,
        )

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

    def _append_recent(self, event: ProgressEvent) -> None:
        self._recent.append(
            RecentProgressEvent(
                event_type=event.event_type,
                message=event.message,
                stage=event.stage,
                metadata=dict(event.metadata),
            )
        )


def _str_or_none(value: object) -> str | None:
    if isinstance(value, str) and value:
        return value
    return None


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
