"""Reusable Rich progress display for creator-facing commands."""

from __future__ import annotations

from time import monotonic

import click
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, TimeElapsedColumn


class CreatorProgress:
    """Show one active stage while retaining a concise completion trail."""

    def __init__(self, *, enabled: bool) -> None:
        self.enabled = enabled
        self.console = Console(file=click.get_text_stream("stderr"), highlight=False)
        self.progress = Progress(
            SpinnerColumn(style="cyan"),
            TextColumn("[cyan]{task.description}[/cyan]"),
            TimeElapsedColumn(),
            console=self.console,
            transient=True,
        )
        self.task_id = None
        self.stage_started_at = 0.0
        self.run_started_at = 0.0
        self.current_message = ""
        self.current_stage = ""
        self.running = False

    def start(self) -> None:
        if not self.enabled or self.running:
            return
        self.run_started_at = monotonic()
        self.progress.start()
        self.running = True

    def advance(self, stage: str, message: str) -> None:
        if not self.enabled:
            return
        if not self.running:
            self.start()
        if self.task_id is not None and stage == self.current_stage:
            self.current_message = message
            self.progress.update(self.task_id, description=message)
            return
        self._finish_current()
        self.current_stage = stage
        self.current_message = message
        self.stage_started_at = monotonic()
        self.task_id = self.progress.add_task(message, total=None)

    def complete(self, message: str, *, details: tuple[str, ...] = ()) -> None:
        if not self.enabled:
            return
        self._finish_current()
        self.stop()
        elapsed = _elapsed_label(monotonic() - self.run_started_at)
        self.console.print(f"[green]READY[/green] {message} in {elapsed}")
        for detail in details:
            self.console.print(f"  [dim]{detail}[/dim]")

    def stop(self) -> None:
        if not self.running:
            return
        self.progress.stop()
        self.running = False

    def _finish_current(self) -> None:
        if self.task_id is None:
            return
        elapsed = _elapsed_label(monotonic() - self.stage_started_at)
        self.progress.remove_task(self.task_id)
        self.task_id = None
        self.current_stage = ""
        self.console.print(f"[green]OK[/green] {self.current_message} [dim]{elapsed}[/dim]")


def _elapsed_label(seconds: float) -> str:
    total = max(0, round(seconds))
    minutes, seconds = divmod(total, 60)
    if minutes:
        return f"{minutes}m {seconds:02d}s"
    return f"{seconds}s"
