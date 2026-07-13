from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from obify.progress.events import ProgressEvent
from obify.progress.catalog import command_progress_verb
from obify.progress.state import ProductionProgressState, ProgressStateStore, elapsed_seconds

_BAR_FILLED = "━"
_BAR_EMPTY = "─"


@dataclass(frozen=True)
class RichProgressTheme:
    title: str = "bold bright_magenta"
    good: str = "bright_magenta"
    warning: str = "yellow"
    error: str = "bright_red"
    muted: str = "dim"
    value: str = "magenta"
    bar_complete: str = "bright_magenta"
    bar_empty: str = "dim"


def progress_theme(name: str | None = None) -> RichProgressTheme:
    value = (name or "pink").strip().lower()
    if value in {"classic", "cyan", "blue"}:
        return RichProgressTheme(
            title="bold cyan",
            good="green",
            warning="yellow",
            error="red",
            muted="dim",
            value="cyan",
            bar_complete="cyan",
            bar_empty="dim",
        )
    if value in {"red", "rose", "pink", "magenta", "reddish-pink", "reddish_pink"}:
        return RichProgressTheme()
    return RichProgressTheme()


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
        self.console.print()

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
        width = _display_width(self.console)
        return Group(
            _fit_line(_header_line(state, width), width),
            _bar_text(state, current, width, self.theme),
            _fit_line(_now_line(state, current), width),
            _fit_line(_work_line(state, current), width),
            _fit_line(_last_line(latest), width),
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
    command = command_progress_verb(state.command)
    episode = state.run.episode_id if state.run else "episode"
    return f"[{theme.good}]{command}:[/{theme.good}] [{theme.value}]{episode}[/{theme.value}]"


def _status_line(state: ProductionProgressState, current: Any | None) -> str:
    command = command_progress_verb(state.command)
    episode = state.run.episode_id if state.run else "episode"
    completed = _completed_stage_count(state)
    total = _total_stage_count(state)
    percent = (completed / max(1, total)) * 100
    elapsed = _format_duration(elapsed_seconds(state))
    bar = _bar(completed, total, width=18)
    status = "failed" if state.failed else "done" if state.finished else "running"
    stage = current.title if current else "Starting"
    return f"{command} {episode} | {status} | {completed}/{total} {percent:5.1f}% {bar} | {elapsed} | {stage}"


def _header_line(state: ProductionProgressState, width: int) -> str:
    command = command_progress_verb(state.command)
    episode = state.run.episode_id if state.run else "episode"
    completed = _completed_stage_count(state)
    total = _total_stage_count(state)
    percent = (completed / max(1, total)) * 100
    elapsed = _format_duration(elapsed_seconds(state))
    status = "failed" if state.failed else "done" if state.finished else "running"
    metrics = f"{percent:5.1f}%  {completed}/{total}  {elapsed}  {status}"
    episode_width = min(56, max(12, width - len(command) - len(metrics) - 4))
    return f"{command}  {_stable_field(episode, episode_width)} {metrics}"


def _bar_text(
    state: ProductionProgressState,
    current: Any | None,
    width: int,
    theme: RichProgressTheme,
):
    from rich.text import Text

    completed = _completed_stage_count(state)
    total = _total_stage_count(state)
    stage = current.title if current else "Starting"
    stage_width = min(32, max(10, width // 3))
    bar_width = min(36, max(10, width - stage_width - 2))
    filled, empty = _bar_segments(completed, total, width=bar_width)

    text = Text(no_wrap=True, overflow="ellipsis")
    text.append(_BAR_FILLED * filled, style=theme.bar_complete)
    text.append(_BAR_EMPTY * empty, style=theme.bar_empty)
    text.append(f"  {_stable_field(stage, stage_width).rstrip()}")
    text.truncate(width, overflow="ellipsis")
    return text


def _now_line(state: ProductionProgressState, current: Any | None) -> str:
    if current is None:
        return "Now   Starting pipeline"
    detail = current.detail or "-"
    return f"Now   {detail}"


def _work_line(state: ProductionProgressState, current: Any | None) -> str:
    if state.current_stage == "assets" and state.assets.current_request_id:
        asset = state.assets
        subject = asset.current_request_id
        if asset.current_kind:
            subject = f"{subject} [{asset.current_kind}]"
        done = asset.completed_requests + asset.skipped_requests + asset.failed_requests
        total = asset.total_requests or 0
        progress = f"{done}/{total}" if total else "-"
        context = " ".join(
            part
            for part in (
                f"scene={asset.current_scene_id}" if asset.current_scene_id else "",
                f"clip={asset.current_clip_id}" if asset.current_clip_id else "",
                f"provider={asset.provider}" if asset.provider else "",
            )
            if part
        )
        output = f" -> {_short_path(asset.current_output_path)}" if asset.current_output_path else ""
        suffix = f" | {context}" if context else ""
        return f"Work  asset {progress}: {asset.current_action or 'working'} {subject}{output}{suffix}"
    if state.current_stage == "render" and state.render.current_job_id:
        output = f" -> {_short_path(state.render.current_output_path)}" if state.render.current_output_path else ""
        renderer = f" | renderer={state.render.current_renderer}" if state.render.current_renderer else ""
        counts = f"done={state.render.completed_jobs} failed={state.render.failed_jobs} queued={state.render.queued_jobs}"
        return f"Work  render {state.render.current_job_id}{output}{renderer} | {counts}"
    if state.activity.stage:
        activity = state.activity
        stage = activity.stage or "stage"
        action = activity.action or activity.status or "working"
        parts = [f"{stage}: {action}"]
        if activity.subject:
            parts.append(activity.subject)
        if activity.progress:
            parts.append(f"({activity.progress})")
        if activity.detail:
            parts.append(f"- {activity.detail}")
        return "Work  " + " ".join(parts)
    if current is not None and current.detail:
        return f"Work  {current.detail}"
    return "Work  -"


def _progress_description(state: ProductionProgressState, stage: str) -> str:
    verb = command_progress_verb(state.command).lower()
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
    if state.current_stage == "assets" and state.assets.current_request_id:
        asset = state.assets
        subject = asset.current_request_id
        if asset.current_kind:
            subject = f"{subject} [{asset.current_kind}]"
        action = asset.current_action or "working"
        progress = ""
        if asset.total_requests:
            done = asset.completed_requests + asset.skipped_requests + asset.failed_requests
            progress = f" {done}/{asset.total_requests}"
        context = " ".join(
            part
            for part in (
                f"scene={asset.current_scene_id}" if asset.current_scene_id else "",
                f"clip={asset.current_clip_id}" if asset.current_clip_id else "",
                f"provider={asset.provider}" if asset.provider else "",
            )
            if part
        )
        output = f" -> {_short_path(asset.current_output_path)}" if asset.current_output_path else ""
        suffix = f" | {context}" if context else ""
        return f"[{theme.muted}]Asset[/{theme.muted}]  {_value(f'{action}{progress} {subject}{output}{suffix}', theme)}"
    if state.command == "render" and state.render.current_job_id:
        if state.render.current_output_path:
            return f"[{theme.muted}]Output[/{theme.muted}]  {_value(f'{state.render.current_job_id} -> {_short_path(state.render.current_output_path)}', theme)}"
        return f"[{theme.muted}]Output[/{theme.muted}]  {_value(state.render.current_job_id, theme)}"
    if current is not None and current.detail:
        return f"[{theme.muted}]Detail[/{theme.muted}]  {current.detail}"
    if state.render.current_output_path:
        return f"[{theme.muted}]Output[/{theme.muted}]  {_short_path(state.render.current_output_path)}"
    return f"[{theme.muted}]Detail[/{theme.muted}]  -"


def _last_line(event: Any | None) -> str:
    if event is None:
        return "Last  Waiting for progress events"
    suffix = ""
    if event.event_type == "stage_finished":
        suffix = " (cache reused)" if event.metadata.get("cached") else " (ran fresh)"
    return f"Last  {event.message}{suffix}"


def _value(value: object, theme: RichProgressTheme) -> str:
    return f"[{theme.value}]{value}[/{theme.value}]"


def _short_path(path: str) -> str:
    normalized = path.replace("\\", "/")
    parts = [part for part in normalized.split("/") if part]
    if len(parts) <= 3:
        return normalized
    return "/".join(parts[-3:])


def _stable_field(value: object, width: int, *, align: str = "left") -> str:
    text = _inline_text(value)
    if width <= 0:
        return ""
    if len(text) > width:
        if width <= 3:
            return text[:width]
        return text[: width - 3] + "..."
    if align == "right":
        return text.rjust(width)
    return text.ljust(width)


def _inline_text(value: object) -> str:
    text = str(value or "-")
    return " ".join(text.split())


def _display_width(console: Any) -> int:
    try:
        width = int(console.width)
    except (TypeError, ValueError):
        width = 100
    return min(140, max(60, width))


def _fit_line(value: str, width: int, *, style: str | None = None):
    from rich.text import Text

    text = Text(value, style=style, no_wrap=True, overflow="ellipsis")
    text.truncate(width, overflow="ellipsis")
    return text


def _bar(completed: int, total: int, *, width: int) -> str:
    filled, empty = _bar_segments(completed, total, width=width)
    return "[" + _BAR_FILLED * filled + _BAR_EMPTY * empty + "]"


def _bar_segments(completed: int, total: int, *, width: int) -> tuple[int, int]:
    total = max(1, total)
    filled = min(width, max(0, round((completed / total) * width)))
    return filled, width - filled


def _format_duration(value: float | None) -> str:
    if value is None:
        return "0s"
    seconds = int(value)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}h{minutes:02d}m"
    if minutes:
        return f"{minutes}m{seconds:02d}s"
    return f"{seconds}s"
