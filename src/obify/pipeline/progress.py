from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from obify.pipeline.context import PipelineContext
from obify.progress import (
    EventProgressReporter,
    ProgressEvent,
    ProgressRunContext,
    ProgressStageSnapshot,
    RichProductionProgressReporter,
    progress_event,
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

    def to_report(self, context: PipelineContext) -> dict[str, Any]:
        return {
            "kind": "obify.v2.pipeline_progress",
            "episode_id": context.episode_id,
            "label": self.label,
            "elapsed_sec": self.elapsed_sec,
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
            self._console.print(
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
            self._status = self._console.status(
                f"[bold cyan]{prefix}[/bold cyan]\n[dim]{display.detail}[/dim]",
                spinner="dots",
            )
            self._status.start()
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
            self._console.print(f"[{style}]{icon}[/{style}] {line}")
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
            self._console.print(f"[red]failed[/red] {display.title} {duration_sec:.1f}s - {error}")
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
            self._console.print(
                f"[bold green]Pipeline checkpoint complete[/bold green] "
                f"({self.journal.elapsed_sec:.1f}s, {len(self.journal.records)} stages)"
            )
            self._console.print(
                f"[dim]progress report: {context.project.relative_path(context.cache.plan_artifact('pipeline-progress'))}[/dim]"
            )
            return
        print(f"Pipeline checkpoint complete ({self.journal.elapsed_sec:.1f}s)")

    def emit(self, event: ProgressEvent) -> None:
        self.journal.emit(event)
        if self.event_reporter is not None:
            self.event_reporter.emit(event)

    def _stop_status(self) -> None:
        if self._status is not None:
            self._status.stop()
            self._status = None

    def _write_report(self) -> None:
        if self._context is None:
            return
        self._context.manifests.write_json(
            self._context.cache.plan_artifact("pipeline-progress"),
            self.journal.to_report(self._context),
        )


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
        )
        return CliProgressReporter(label=label, enabled=False, event_reporter=rich_reporter)
    rich_reporter = RichProductionProgressReporter(
        live=True,
        refresh_per_second=_progress_refresh_per_second(settings or {}),
        screen=_progress_screen(settings or {}),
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
        return 1.0
    return min(4.0, max(0.5, refresh))


def _progress_screen(settings: dict[str, Any]) -> bool:
    raw = settings.get("progress")
    if isinstance(raw, dict) and isinstance(raw.get("screen"), bool):
        return bool(raw["screen"])
    return False


def stage_display(stage_name: str) -> StageDisplay:
    return _STAGE_DISPLAYS.get(
        stage_name,
        StageDisplay(title=_titleize(stage_name), detail="Running production stage.", group="Pipeline"),
    )


def _titleize(value: str) -> str:
    return " ".join(part.capitalize() for part in value.replace("_", " ").split())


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


def _jsonable_event_metadata(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _jsonable_event_metadata(item) for key, item in value.items()}
    if isinstance(value, tuple | list):
        return [_jsonable_event_metadata(item) for item in value]
    if isinstance(value, str | int | float | bool) or value is None:
        return value
    return str(value)


_STAGE_DISPLAYS: dict[str, StageDisplay] = {
    "research": StageDisplay("Research Setup", "Checking supplied research and source policy.", "Planning"),
    "planning_bundle": StageDisplay("Plan Director", "Bundling producer, retention, and story structure in one call.", "Planning"),
    "production_brief": StageDisplay("Producer", "Shaping the video promise, angle, and production constraints.", "Planning"),
    "brief_research": StageDisplay("Deep Research", "Collecting or normalizing source-grounded research when required.", "Planning"),
    "retention": StageDisplay("Retention Director", "Building hooks, tension, reveal ladder, and payoff.", "Planning"),
    "editorial": StageDisplay("Story Editor", "Turning the idea into a structured episode progression.", "Planning"),
    "script": StageDisplay("Scene Writer", "Writing the narrated script and visual anchors.", "Planning"),
    "script_quality": StageDisplay("Script Review", "Checking pacing, target duration, hook strength, and clarity.", "Planning"),
    "scene": StageDisplay("Scene Planner", "Converting the script into scenes and visual beats.", "Planning"),
    "source_grounding_repair": StageDisplay("Source Grounding", "Repairing or softening unsupported factual handoffs.", "Planning"),
    "evidence_binder": StageDisplay("Evidence Binder", "Aligning claims and sources with script scenes.", "Planning"),
    "plan_quality": StageDisplay("Plan Quality", "Checking readiness before media preparation.", "Planning"),
    "upload_package": StageDisplay("Upload Package", "Planning title, description, chapters, tags, and thumbnail concepts.", "Planning"),
    "voiceover_direction": StageDisplay("Voice Director", "Preparing performed narration for voice generation.", "Preparation"),
    "voiceover": StageDisplay("Voiceover", "Generating narration and provider timing metadata.", "Preparation"),
    "timing": StageDisplay("Timing", "Aligning scenes and narration to voice timing.", "Preparation"),
    "clip_planning": StageDisplay("Clip Planner", "Splitting timed scenes into visual beats.", "Preparation"),
    "visual": StageDisplay("Visual Director", "Designing image/video prompts and media choices.", "Preparation"),
    "character_reference": StageDisplay("Character References", "Creating or reusing continuity references.", "Preparation"),
    "continuity": StageDisplay("Continuity", "Checking character and visual consistency.", "Preparation"),
    "sound": StageDisplay("Sound Director", "Planning music, ambience, and sound effects.", "Preparation"),
    "asset_decision": StageDisplay("Asset Decisions", "Choosing reuse, import, generation, or placeholders.", "Preparation"),
    "asset": StageDisplay("Asset Generation", "Producing or loading media assets.", "Preparation"),
    "visual_quality": StageDisplay("Visual Review", "Reviewing generated visuals against the brief.", "Preparation"),
    "visual_repair": StageDisplay("Visual Repair", "Repairing visuals that miss the creative brief.", "Preparation"),
    "depth_maps": StageDisplay("Depth Maps", "Preparing depth maps for local cinematic motion.", "Rendering"),
    "motion_render": StageDisplay("Motion Render", "Rendering image clips into timed motion clips.", "Rendering"),
    "motion_quality": StageDisplay("Motion Quality", "Checking motion clips before scene assembly.", "Rendering"),
    "render": StageDisplay("Render Jobs", "Rendering scene segments.", "Rendering"),
    "assembly": StageDisplay("Assembly", "Combining rendered segments into one video.", "Rendering"),
    "audio_mix": StageDisplay("Audio Mix", "Balancing voiceover, music, ambience, and SFX.", "Rendering"),
    "subtitles": StageDisplay("Subtitles", "Writing caption sidecars from voice timing.", "Rendering"),
    "review": StageDisplay("Final Review", "Checking publish readiness and final quality.", "Review"),
}
