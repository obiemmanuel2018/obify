from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from obify.progress.events import ProgressEvent
from obify.progress.state import ProductionProgressState, ProgressStateStore


@dataclass(frozen=True)
class RichProgressTheme:
    title: str = "bold cyan"
    good: str = "green"
    warning: str = "yellow"
    error: str = "red"
    muted: str = "dim"
    value: str = "cyan"


class RichProductionProgressReporter:
    """Small Rich progress block for Obify command runs."""

    def __init__(
        self,
        *,
        console: Any | None = None,
        live: bool = False,
        refresh_per_second: float = 1.0,
        screen: bool = False,
        theme: RichProgressTheme | None = None,
    ) -> None:
        from rich.console import Console

        self.console = console or Console()
        self.live_enabled = live
        self.refresh_per_second = refresh_per_second
        self.screen = screen
        self.theme = theme or RichProgressTheme()
        self.store = ProgressStateStore()
        self._live = None

    @property
    def state(self) -> ProductionProgressState:
        return self.store.state

    def start(self) -> None:
        if not self.live_enabled or self._live is not None:
            return
        from rich.live import Live

        self._live = Live(
            self.renderable(),
            console=self.console,
            refresh_per_second=self.refresh_per_second,
            transient=False,
            screen=self.screen,
            vertical_overflow="visible",
        )
        self._live.start()

    def stop(self) -> None:
        if self._live is None:
            return
        self._live.stop()
        self._live = None

    def emit(self, event: ProgressEvent) -> None:
        self.store.apply(event)
        if self.live_enabled:
            self.start()
            if self._live is not None:
                self._live.update(self.renderable())
            if event.event_type in {"run_finished", "stage_failed"}:
                self.stop()

    def renderable(self):
        from rich.console import Group

        state = self.store.state
        current = _current_stage_snapshot(state)
        latest = _last_meaningful_event(state)
        return Group(
            _title_line(state, self.theme),
            self._progress_row(state, current),
            _detail_line(state, current, self.theme),
            _cache_line(state, self.theme),
            _last_line(latest, self.theme),
        )

    def _progress_row(self, state: ProductionProgressState, current: Any | None):
        from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn

        completed = _completed_stage_count(state)
        total = _total_stage_count(state)
        stage = current.title if current else "Starting"
        description = _progress_description(state, stage)

        progress = Progress(
            SpinnerColumn("line", style=self.theme.value),
            TextColumn("[bold]{task.description}"),
            TextColumn("[dim]elapsed[/dim]"),
            TimeElapsedColumn(),
            BarColumn(bar_width=28, complete_style=self.theme.value, finished_style=self.theme.good),
            TextColumn("[cyan]{task.completed:.0f}/{task.total:.0f}[/cyan]"),
            TextColumn("[dim]{task.percentage:>5.1f}%[/dim]"),
            console=self.console,
            transient=False,
            expand=False,
        )
        task_id = progress.add_task(description, total=max(1, total))
        progress.update(task_id, completed=min(completed, total))
        if state.failed:
            progress.update(task_id, description=f"failed {stage}")
        if state.finished:
            progress.update(task_id, description=f"done {stage}", completed=max(1, total))
        return progress


def _title_line(state: ProductionProgressState, theme: RichProgressTheme) -> str:
    command = _command_verb(state.command)
    episode = state.run.episode_id if state.run else "episode"
    return f"[{theme.good}]{command}:[/{theme.good}] [{theme.value}]{episode}[/{theme.value}]"


def _command_verb(command: str | None) -> str:
    labels = {
        "plan": "Planning",
        "prepare": "Preparing",
        "render": "Rendering",
        "review": "Reviewing",
        "produce": "Producing",
    }
    return labels.get(command or "", "Running")


def _progress_description(state: ProductionProgressState, stage: str) -> str:
    verb = _command_verb(state.command).lower()
    return f"{verb} {stage}"


def _current_stage_snapshot(state: ProductionProgressState):
    if state.current_stage and state.current_stage in state.stages:
        return state.stages[state.current_stage]
    running = [stage for stage in state.stages.values() if stage.status == "running"]
    if running:
        return sorted(running, key=lambda stage: stage.index or 999)[-1]
    if state.stages:
        return sorted(state.stages.values(), key=lambda stage: stage.index or 999)[-1]
    return None


def _completed_stage_count(state: ProductionProgressState) -> int:
    return sum(1 for stage in state.stages.values() if stage.status in {"done", "cached", "skipped"})


def _total_stage_count(state: ProductionProgressState) -> int:
    if state.run and state.run.stage_count:
        return state.run.stage_count
    totals = [stage.total for stage in state.stages.values() if stage.total]
    if totals:
        return max(totals)
    return max(1, len(state.stages))


def _last_meaningful_event(state: ProductionProgressState):
    for event in reversed(state.recent_events):
        if event.event_type not in {"run_started", "stage_started"}:
            return event
    return state.recent_events[-1] if state.recent_events else None


def _cache_line(state: ProductionProgressState, theme: RichProgressTheme) -> str:
    cached = sum(1 for stage in state.stages.values() if stage.status == "cached")
    fresh = sum(1 for stage in state.stages.values() if stage.status == "done")
    running = sum(1 for stage in state.stages.values() if stage.status == "running")
    skipped = sum(1 for stage in state.stages.values() if stage.status == "skipped")
    parts = [
        f"[{theme.value}]{cached} reused[/{theme.value}]",
        f"[{theme.good}]{fresh} fresh[/{theme.good}]",
    ]
    if running:
        parts.append(f"[{theme.warning}]{running} running[/{theme.warning}]")
    if skipped:
        parts.append(f"[{theme.muted}]{skipped} skipped[/{theme.muted}]")
    return f"[{theme.muted}]Cache:[/{theme.muted}] " + " | ".join(parts)


def _detail_line(state: ProductionProgressState, current: Any | None, theme: RichProgressTheme) -> str:
    if state.command == "render" and state.render.current_job_id:
        if state.render.current_output_path:
            return f"[{theme.muted}]Output[/{theme.muted}]  {_value(f'{state.render.current_job_id} -> {_short_path(state.render.current_output_path)}', theme)}"
        return f"[{theme.muted}]Output[/{theme.muted}]  {_value(state.render.current_job_id, theme)}"
    if current is not None and current.detail:
        return f"[{theme.muted}]Detail[/{theme.muted}]  {current.detail}"
    if state.render.current_output_path:
        return f"[{theme.muted}]Output[/{theme.muted}]  {_short_path(state.render.current_output_path)}"
    return f"[{theme.muted}]Detail[/{theme.muted}]  -"


def _last_line(event: Any | None, theme: RichProgressTheme) -> str:
    if event is None:
        return f"[{theme.muted}]Last:[/{theme.muted}] {_value('Waiting for progress events', theme)}"
    style = theme.good if event.event_type.endswith("finished") else theme.value
    if event.event_type == "stage_failed":
        style = theme.error
    suffix = ""
    if event.event_type == "stage_finished":
        suffix = " (cache reused)" if event.metadata.get("cached") else " (ran fresh)"
    return f"[{theme.muted}]Last:[/{theme.muted}] [{style}]{event.message}{suffix}[/{style}]"


def _value(value: object, theme: RichProgressTheme) -> str:
    return f"[{theme.value}]{value}[/{theme.value}]"


def _short_path(path: str) -> str:
    normalized = path.replace("\\", "/")
    parts = [part for part in normalized.split("/") if part]
    if len(parts) <= 3:
        return normalized
    return "/".join(parts[-3:])
