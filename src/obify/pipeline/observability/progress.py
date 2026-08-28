from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from obify.pipeline.contracts.context import PipelineContext
from obify.progress import (
    EventProgressReporter,
    ProgressEvent,
    ProgressRunContext,
    ProgressStageSnapshot,
    ProgressStateStore,
    RichProductionProgressReporter,
    progress_theme,
    progress_event,
)
from obify.progress.state import ProductionProgressState, elapsed_seconds
from obify.progress.catalog import stage_progress_copy


def _is_invalid_console_handle(exc: OSError) -> bool:
    """Identify the short-lived Windows console-handle race from Rich/Colorama."""

    return (
        getattr(exc, "winerror", None) == 6
        or exc.errno == 6
        or "Windows error: 6" in str(exc)
    )


@dataclass(frozen=True)
class StageDisplay:
    title: str
    detail: str
    group: str


@dataclass(frozen=True)
class StageProgressRecord:
    stage: str
    title: str
    group: str
    status: str
    duration_sec: float
    cached: bool = False
    detail: str | None = None
    error: str | None = None


class ProgressReporter(Protocol):
    def run_started(self, context: PipelineContext, stages: tuple[str, ...], *, label: str) -> None:
        ...

    def stage_started(self, stage_name: str, *, index: int, total: int) -> None:
        ...

    def stage_finished(self, stage_name: str, *, duration_sec: float, cached: bool) -> None:
        ...

    def stage_failed(self, stage_name: str, *, duration_sec: float, error: BaseException) -> None:
        ...

    def run_finished(self, context: PipelineContext) -> None:
        ...

    def emit(self, event: ProgressEvent) -> None:
        ...


class NullProgressReporter:
    def run_started(self, context: PipelineContext, stages: tuple[str, ...], *, label: str) -> None:
        del context, stages, label

    def stage_started(self, stage_name: str, *, index: int, total: int) -> None:
        del stage_name, index, total

    def stage_finished(self, stage_name: str, *, duration_sec: float, cached: bool) -> None:
        del stage_name, duration_sec, cached

    def stage_failed(self, stage_name: str, *, duration_sec: float, error: BaseException) -> None:
        del stage_name, duration_sec, error

    def run_finished(self, context: PipelineContext) -> None:
        del context

    def emit(self, event: ProgressEvent) -> None:
        del event


@dataclass
class PipelineProgressJournal:
    label: str
    started_at: float = field(default_factory=time.perf_counter)
    records: list[StageProgressRecord] = field(default_factory=list)
    events: list[ProgressEvent] = field(default_factory=list)

    def add(self, record: StageProgressRecord) -> None:
        self.records.append(record)

    def emit(self, event: ProgressEvent) -> None:
        self.events.append(event)

    @property
    def elapsed_sec(self) -> float:
        return round(time.perf_counter() - self.started_at, 3)

    def to_report(
        self,
        context: PipelineContext,
        *,
        state: ProductionProgressState | None = None,
        stages: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        state_report = _progress_state_report(context, state, stages=stages) if state is not None else {}
        return {
            "kind": "obify.v2.pipeline_progress",
            "episode_id": context.episode_id,
            "label": self.label,
            "elapsed_sec": self.elapsed_sec,
            "progress_log": context.project.relative_path(context.project.logs_dir / "progress.ndjson"),
            **state_report,
            "stage_count": len(self.records),
            "completed_stage_count": sum(1 for item in self.records if item.status in {"done", "cached"}),
            "failed_stage_count": sum(1 for item in self.records if item.status == "failed"),
            "cached_stage_count": sum(1 for item in self.records if item.cached),
            "stages": [
                {
                    "stage": item.stage,
                    "title": item.title,
                    "group": item.group,
                    "status": item.status,
                    "duration_sec": round(item.duration_sec, 3),
                    "cached": item.cached,
                    **({"detail": item.detail} if item.detail else {}),
                    **({"error": item.error} if item.error else {}),
                }
                for item in self.records
            ],
            "events": [_event_report(event) for event in self.events[-200:]],
        }


class CliProgressReporter:
    """Terminal progress for the production pipeline with Rich and plain modes."""

    def __init__(
        self,
        *,
        label: str = "run",
        enabled: bool = True,
        use_rich: bool = True,
        event_reporter: EventProgressReporter | None = None,
    ):
        self.label = label
        self.enabled = enabled
        self.use_rich = use_rich
        self.event_reporter = event_reporter
        self.journal = PipelineProgressJournal(label=label)
        self.state_store = ProgressStateStore()
        self._context: PipelineContext | None = None
        self._stages: tuple[str, ...] = ()
        self._status = None
        self._console = None
        if enabled and use_rich:
            try:
                from rich.console import Console

                self._console = Console()
            except Exception:
                self._console = None

    def run_started(self, context: PipelineContext, stages: tuple[str, ...], *, label: str) -> None:
        self.label = label
        self.journal = PipelineProgressJournal(label=label)
        self.state_store = ProgressStateStore()
        self._context = context
        self._stages = stages
        self.emit(
            progress_event(
                "run_started",
                f"{label} started",
                command=label,
                run=_run_context(context, command=label, stages=stages),
                metadata={"stages": stages},
            )
        )
        if not self.enabled:
            return
        if self._console is not None:
            from rich.panel import Panel
            from rich.table import Table

            table = Table.grid(padding=(0, 2))
            table.add_column(style="bold")
            table.add_column()
            table.add_row("Episode", context.episode_id)
            table.add_row("Command", label)
            table.add_row("Stages", str(len(stages)))
            self._safe_console_print(
                Panel(
                    table,
                    title="[bold cyan]Obify Production Progress[/bold cyan]",
                    border_style="cyan",
                )
            )
            return
        print(f"Obify {label}: {context.episode_id} ({len(stages)} stages)")

    def stage_started(self, stage_name: str, *, index: int, total: int) -> None:
        display = stage_display(stage_name)
        self.emit(
            progress_event(
                "stage_started",
                f"{display.title} started",
                command=self.label,
                stage=stage_name,
                run=_run_context(self._context, command=self.label, stages=self._stages),
                stage_snapshot=_stage_snapshot(
                    stage_name,
                    status="running",
                    index=index,
                    total=total,
                    detail=display.detail,
                ),
            )
        )
        if not self.enabled:
            return
        prefix = f"[{index:02d}/{total:02d}] {display.title}"
        if self._console is not None:
            self._stop_status()
            try:
                self._status = self._console.status(
                    f"[bold cyan]{prefix}[/bold cyan]\n[dim]{display.detail}[/dim]",
                    spinner="dots",
                )
                self._status.start()
            except OSError as exc:
                if not _is_invalid_console_handle(exc):
                    raise
                self._disable_console_output()
            return
        print(f"{prefix} ... {display.detail}")

    def stage_finished(self, stage_name: str, *, duration_sec: float, cached: bool) -> None:
        display = stage_display(stage_name)
        status = "cached" if cached else "done"
        self.emit(
            progress_event(
                "stage_finished",
                f"{display.title} {status}",
                command=self.label,
                stage=stage_name,
                run=_run_context(self._context, command=self.label, stages=self._stages),
                stage_snapshot=_stage_snapshot(
                    stage_name,
                    status=status,
                    duration_sec=duration_sec,
                    detail=display.detail,
                ),
                metadata={"cached": cached},
            )
        )
        self.journal.add(
            StageProgressRecord(
                stage=stage_name,
                title=display.title,
                group=display.group,
                status=status,
                duration_sec=duration_sec,
                cached=cached,
                detail=display.detail,
            )
        )
        self._write_report()
        if not self.enabled:
            return
        self._stop_status()
        line = f"{display.title} {status} {duration_sec:.1f}s"
        if self._console is not None:
            style = "blue" if cached else "green"
            icon = "cached" if cached else "done"
            self._safe_console_print(f"[{style}]{icon}[/{style}] {line}")
            return
        print(line)

    def stage_failed(self, stage_name: str, *, duration_sec: float, error: BaseException) -> None:
        display = stage_display(stage_name)
        self.emit(
            progress_event(
                "stage_failed",
                f"{display.title} failed",
                command=self.label,
                stage=stage_name,
                run=_run_context(self._context, command=self.label, stages=self._stages),
                stage_snapshot=_stage_snapshot(
                    stage_name,
                    status="failed",
                    duration_sec=duration_sec,
                    detail=display.detail,
                    error=str(error),
                ),
                metadata={"error": str(error)},
            )
        )
        self.journal.add(
            StageProgressRecord(
                stage=stage_name,
                title=display.title,
                group=display.group,
                status="failed",
                duration_sec=duration_sec,
                detail=display.detail,
                error=str(error),
            )
        )
        self._write_report()
        if not self.enabled:
            return
        self._stop_status()
        if self._console is not None:
            self._safe_console_print(
                f"[red]failed[/red] {display.title} {duration_sec:.1f}s - {error}"
            )
            return
        print(f"{display.title} failed {duration_sec:.1f}s - {error}")

    def run_finished(self, context: PipelineContext) -> None:
        self._context = context
        self.emit(
            progress_event(
                "run_finished",
                f"{self.label} finished",
                command=self.label,
                run=_run_context(context, command=self.label, stages=self._stages),
                metadata={"elapsed_sec": self.journal.elapsed_sec},
            )
        )
        self._write_report()
        if not self.enabled:
            return
        if self._console is not None:
            self._safe_console_print(
                f"[bold green]Pipeline checkpoint complete[/bold green] "
                f"({self.journal.elapsed_sec:.1f}s, {len(self.journal.records)} stages)"
            )
            self._safe_console_print(
                f"[dim]progress report: {context.project.relative_path(context.cache.plan_artifact('pipeline-progress'))}[/dim]"
            )
            return
        print(f"Pipeline checkpoint complete ({self.journal.elapsed_sec:.1f}s)")

    def emit(self, event: ProgressEvent) -> None:
        self.journal.emit(event)
        self.state_store.apply(event)
        self._append_event_log(event)
        self._write_report()
        if self.event_reporter is not None:
            self.event_reporter.emit(event)

    def _stop_status(self) -> None:
        if self._status is not None:
            try:
                self._status.stop()
            except OSError as exc:
                if not _is_invalid_console_handle(exc):
                    raise
                self._disable_console_output()
            self._status = None

    def _safe_console_print(self, value: object) -> None:
        if self._console is None:
            return
        try:
            self._console.print(value)
        except OSError as exc:
            if not _is_invalid_console_handle(exc):
                raise
            self._disable_console_output()

    def _disable_console_output(self) -> None:
        """Keep pipeline work running when the terminal disappears mid-refresh."""

        self._console = None
        self._status = None

    def _write_report(self) -> None:
        if self._context is None:
            return
        self._context.ensure_structure()
        self._context.manifests.write_json(
            self._context.cache.plan_artifact("pipeline-progress"),
            self.journal.to_report(
                self._context,
                state=self.state_store.state,
                stages=self._stages,
            ),
        )

    def _append_event_log(self, event: ProgressEvent) -> None:
        if self._context is None:
            return
        self._context.ensure_structure()
        path = self._context.project.logs_dir / "progress.ndjson"
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(_event_report(event), ensure_ascii=False, sort_keys=True) + "\n")


def create_cli_progress_reporter(
    *,
    label: str,
    settings: dict[str, Any] | None = None,
    enabled: bool = True,
) -> ProgressReporter:
    """Create the preferred CLI progress reporter for a command."""

    style = _progress_style(settings or {})
    if not enabled or style == "off":
        return CliProgressReporter(label=label, enabled=False)
    if style == "plain":
        return CliProgressReporter(label=label, enabled=True, use_rich=False)
    if style == "classic":
        return CliProgressReporter(label=label, enabled=True, use_rich=True)
    if style in {"minimal", "rich"}:
        rich_reporter = RichProductionProgressReporter(
            live=True,
            refresh_per_second=_progress_refresh_per_second(settings or {}),
            screen=_progress_screen(settings or {}),
            theme=progress_theme(_progress_theme(settings or {})),
        )
        return CliProgressReporter(label=label, enabled=False, event_reporter=rich_reporter)
    rich_reporter = RichProductionProgressReporter(
        live=True,
        refresh_per_second=_progress_refresh_per_second(settings or {}),
        screen=_progress_screen(settings or {}),
        theme=progress_theme(_progress_theme(settings or {})),
    )
    return CliProgressReporter(label=label, enabled=False, event_reporter=rich_reporter)


def _progress_style(settings: dict[str, Any]) -> str:
    raw = settings.get("progress")
    allowed = {"minimal", "rich", "classic", "plain", "off"}
    if isinstance(raw, dict):
        value = raw.get("ui") or raw.get("style")
        if isinstance(value, str) and value.strip().lower() in allowed:
            return value.strip().lower()
        if raw.get("enabled") is False:
            return "off"
    value = settings.get("progress_ui") or settings.get("progress_style")
    if isinstance(value, str) and value.strip().lower() in allowed:
        return value.strip().lower()
    return "minimal"


def _progress_refresh_per_second(settings: dict[str, Any]) -> float:
    raw = settings.get("progress")
    value = raw.get("refresh_per_second") if isinstance(raw, dict) else None
    try:
        refresh = float(value)
    except (TypeError, ValueError):
        return 4.0
    return min(4.0, max(0.5, refresh))


def _progress_screen(settings: dict[str, Any]) -> bool:
    raw = settings.get("progress")
    if isinstance(raw, dict) and isinstance(raw.get("screen"), bool):
        return bool(raw["screen"])
    return False


def _progress_theme(settings: dict[str, Any]) -> str:
    raw = settings.get("progress")
    if isinstance(raw, dict) and isinstance(raw.get("theme"), str):
        return raw["theme"].strip().lower()
    value = settings.get("progress_theme")
    if isinstance(value, str):
        return value.strip().lower()
    return "pink"


def stage_display(stage_name: str) -> StageDisplay:
    copy = stage_progress_copy(stage_name)
    return StageDisplay(title=copy.title, detail=copy.purpose, group=copy.group)


def _run_context(
    context: PipelineContext | None,
    *,
    command: str,
    stages: tuple[str, ...],
) -> ProgressRunContext | None:
    if context is None:
        return None
    production_mode = context.settings.get("production_mode")
    return ProgressRunContext(
        command=command,
        episode_id=context.episode_id,
        project_root=str(context.project.root),
        production_mode=str(production_mode) if production_mode is not None else None,
        stage_count=len(stages),
    )


def _stage_snapshot(
    stage_name: str,
    *,
    status: Literal["pending", "running", "done", "cached", "failed", "skipped"],
    index: int | None = None,
    total: int | None = None,
    duration_sec: float | None = None,
    detail: str | None = None,
    error: str | None = None,
) -> ProgressStageSnapshot:
    display = stage_display(stage_name)
    return ProgressStageSnapshot(
        name=stage_name,
        title=display.title,
        group=display.group,
        status=status,
        index=index,
        total=total,
        duration_sec=duration_sec,
        detail=detail,
        error=error,
    )


def _event_report(event: ProgressEvent) -> dict[str, Any]:
    return {
        "event_type": event.event_type,
        "message": event.message,
        "created_at": round(event.created_at, 3),
        **({"command": event.command} if event.command else {}),
        **({"stage": event.stage} if event.stage else {}),
        **({"run": _run_report(event.run)} if event.run else {}),
        **({"stage_snapshot": _stage_snapshot_report(event.stage_snapshot)} if event.stage_snapshot else {}),
        **({"metadata": _jsonable_event_metadata(event.metadata)} if event.metadata else {}),
    }


def _run_report(run: ProgressRunContext) -> dict[str, Any]:
    return {
        "command": run.command,
        "episode_id": run.episode_id,
        "project_root": run.project_root,
        **({"production_mode": run.production_mode} if run.production_mode else {}),
        **({"stage_count": run.stage_count} if run.stage_count is not None else {}),
        **({"metadata": _jsonable_event_metadata(run.metadata)} if run.metadata else {}),
    }


def _stage_snapshot_report(snapshot: ProgressStageSnapshot) -> dict[str, Any]:
    return {
        "name": snapshot.name,
        "title": snapshot.title,
        "group": snapshot.group,
        "status": snapshot.status,
        **({"index": snapshot.index} if snapshot.index is not None else {}),
        **({"total": snapshot.total} if snapshot.total is not None else {}),
        **({"duration_sec": round(snapshot.duration_sec, 3)} if snapshot.duration_sec is not None else {}),
        **({"detail": snapshot.detail} if snapshot.detail else {}),
        **({"error": snapshot.error} if snapshot.error else {}),
        **({"metadata": _jsonable_event_metadata(snapshot.metadata)} if snapshot.metadata else {}),
    }


def _progress_state_report(
    context: PipelineContext,
    state: ProductionProgressState,
    *,
    stages: tuple[str, ...],
) -> dict[str, Any]:
    latest = state.recent_events[-1] if state.recent_events else None
    return {
        "status": "failed" if state.failed else "finished" if state.finished else "running",
        "command": state.command,
        "current_stage": state.current_stage,
        "resume_stage": _first_incomplete_stage(state, stages),
        "remaining_stage_count": _remaining_stage_count(state, stages),
        "run_stage_count": state.run.stage_count if state.run else len(stages),
        "elapsed_wall_sec": round(elapsed_seconds(state) or 0.0, 3),
        "current_work": _current_work_report(context, state),
        "stage_activity": _stage_activity_report(state),
        "asset_progress": _asset_progress_report(state),
        "render_progress": _render_progress_report(state),
        "files": _files_report(state),
        "stage_snapshots": [
            _stage_snapshot_report(snapshot)
            for snapshot in sorted(state.stages.values(), key=lambda item: item.index or 999)
        ],
        "latest_event": _recent_event_report(latest) if latest else None,
    }


def _current_work_report(context: PipelineContext, state: ProductionProgressState) -> dict[str, Any]:
    if state.current_stage == "assets" and state.assets.current_request_id:
        asset = state.assets
        return {
            "kind": "asset",
            "action": asset.current_action,
            "request_id": asset.current_request_id,
            "asset_kind": asset.current_kind,
            "scene_id": asset.current_scene_id,
            "clip_id": asset.current_clip_id,
            "provider": asset.provider,
            "output_path": asset.current_output_path,
            "completed": asset.completed_requests,
            "skipped": asset.skipped_requests,
            "failed": asset.failed_requests,
            "total": asset.total_requests,
        }
    if state.current_stage == "render" and state.render.current_job_id:
        render = state.render
        return {
            "kind": "render",
            "job_id": render.current_job_id,
            "renderer": render.current_renderer,
            "output_path": render.current_output_path,
            "completed": render.completed_jobs,
            "failed": render.failed_jobs,
            "queued": render.queued_jobs,
        }
    if state.activity.stage:
        return {
            "kind": "stage_activity",
            "stage": state.activity.stage,
            "action": state.activity.action,
            "subject": state.activity.subject,
            "progress": state.activity.progress,
            "detail": state.activity.detail,
            "status": state.activity.status,
        }
    if state.current_stage and state.current_stage in state.stages:
        snapshot = state.stages[state.current_stage]
        return {
            "kind": "stage",
            "stage": snapshot.name,
            "title": snapshot.title,
            "detail": snapshot.detail,
            "status": snapshot.status,
        }
    return {"kind": "idle", "project": context.project.relative_path(context.project.root)}


def _stage_activity_report(state: ProductionProgressState) -> dict[str, Any]:
    activity = state.activity
    return {
        "stage": activity.stage,
        "action": activity.action,
        "subject": activity.subject,
        "progress": activity.progress,
        "detail": activity.detail,
        "status": activity.status,
    }


def _asset_progress_report(state: ProductionProgressState) -> dict[str, Any]:
    asset = state.assets
    return {
        "current_request_id": asset.current_request_id,
        "current_kind": asset.current_kind,
        "current_action": asset.current_action,
        "current_output_path": asset.current_output_path,
        "current_scene_id": asset.current_scene_id,
        "current_clip_id": asset.current_clip_id,
        "provider": asset.provider,
        "completed_requests": asset.completed_requests,
        "skipped_requests": asset.skipped_requests,
        "failed_requests": asset.failed_requests,
        "total_requests": asset.total_requests,
    }


def _render_progress_report(state: ProductionProgressState) -> dict[str, Any]:
    render = state.render
    return {
        "current_job_id": render.current_job_id,
        "current_renderer": render.current_renderer,
        "current_output_path": render.current_output_path,
        "completed_jobs": render.completed_jobs,
        "failed_jobs": render.failed_jobs,
        "queued_jobs": render.queued_jobs,
    }


def _files_report(state: ProductionProgressState) -> dict[str, Any]:
    files = state.files
    return {
        "project_path": files.project_path,
        "log_path": files.log_path,
        "output_path": files.output_path,
        "handoff_path": files.handoff_path,
    }


def _recent_event_report(event: Any) -> dict[str, Any]:
    return {
        "event_type": event.event_type,
        "message": event.message,
        **({"stage": event.stage} if event.stage else {}),
        **({"metadata": _jsonable_event_metadata(event.metadata)} if event.metadata else {}),
    }


def _first_incomplete_stage(state: ProductionProgressState, stages: tuple[str, ...]) -> str | None:
    complete_statuses = {"done", "cached", "skipped"}
    for stage in stages:
        snapshot = state.stages.get(stage)
        if snapshot is None or snapshot.status not in complete_statuses:
            return stage
    return None


def _remaining_stage_count(state: ProductionProgressState, stages: tuple[str, ...]) -> int:
    complete_statuses = {"done", "cached", "skipped"}
    return sum(
        1
        for stage in stages
        if state.stages.get(stage) is None or state.stages[stage].status not in complete_statuses
    )


def _jsonable_event_metadata(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _jsonable_event_metadata(item) for key, item in value.items()}
    if isinstance(value, tuple | list):
        return [_jsonable_event_metadata(item) for item in value]
    if isinstance(value, str | int | float | bool) or value is None:
        return value
    return str(value)
