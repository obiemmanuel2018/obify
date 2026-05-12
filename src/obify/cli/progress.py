from __future__ import annotations

import sys
from contextlib import contextmanager
from typing import Iterator, Protocol

from rich.console import Console
from rich.progress import (
    BarColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
)


class RenderProgress(Protocol):
    """A handle for reporting progress on a single render."""

    def update(self, fraction: float) -> None: ...


class BuildProgress:
    """Single-video progress bar used by `obify build` for one render."""

    def __init__(self, *, video_name: str, console: Console | None = None):
        self.video_name = video_name
        self.console = console or Console(file=sys.stderr)
        self._progress: Progress | None = None
        self._task_id = None

    def __enter__(self) -> RenderProgress:
        if self.console.is_terminal:
            self._progress = Progress(
                SpinnerColumn(),
                TextColumn("[bold]{task.description}"),
                BarColumn(),
                TextColumn("{task.percentage:>5.1f}%"),
                TextColumn("•"),
                TimeElapsedColumn(),
                TextColumn("/"),
                TimeRemainingColumn(),
                console=self.console,
                transient=False,
            )
            self._progress.__enter__()
            self._task_id = self._progress.add_task(
                f"Rendering {self.video_name}", total=1.0
            )
            return _LiveTaskProgress(self._progress, self._task_id)
        # Non-interactive: just log start/end.
        self.console.print(f"[obify] rendering {self.video_name}")
        return _LogProgress(self.console, self.video_name)

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._progress is not None:
            self._progress.__exit__(exc_type, exc_val, exc_tb)

    def set_status(self, label: str) -> None:
        """Update the spinner's current-activity label.

        In TTY mode, replaces the spinner text in place (no extra lines added).
        In non-TTY mode, prints a single log line.
        """
        if self._progress is not None and self._task_id is not None:
            self._progress.update(
                self._task_id,
                description=f"{self.video_name} · {label}",
            )
        else:
            self.console.print(f"[obify] {label}")


class BatchProgress:
    """Nested progress: outer batch counter + inner per-video bar.

    Use::

        with BatchProgress(total_videos=50, console=...) as bp:
            for video in videos:
                with bp.start_video(video.name) as rp:
                    renderer.render(req, progress_cb=rp.update)
                bp.video_done(status="rendered")  # or "skipped" / "failed"
    """

    def __init__(self, *, total_videos: int, console: Console | None = None):
        self.total_videos = total_videos
        self.console = console or Console(file=sys.stderr)
        self._progress: Progress | None = None
        self._batch_task = None
        self._video_task = None
        self._counts = {"rendered": 0, "skipped": 0, "failed": 0}
        self._is_tty = self.console.is_terminal
        self._current_video_name: str | None = None

    def __enter__(self) -> "BatchProgress":
        if self._is_tty:
            self._progress = Progress(
                SpinnerColumn(),
                TextColumn("[bold]{task.description}"),
                BarColumn(),
                TextColumn("{task.completed}/{task.total}"),
                TextColumn("•"),
                TimeElapsedColumn(),
                TextColumn("ETA"),
                TimeRemainingColumn(),
                console=self.console,
                transient=False,
            )
            self._progress.__enter__()
            self._batch_task = self._progress.add_task(
                "Batch progress", total=self.total_videos
            )
        else:
            self.console.print(f"[obify] starting batch of {self.total_videos} videos")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._progress is not None:
            self._progress.__exit__(exc_type, exc_val, exc_tb)
        # Final summary line, after live display closes.
        self.console.print(
            f"[obify] batch done: "
            f"{self._counts['rendered']} rendered, "
            f"{self._counts['skipped']} skipped, "
            f"{self._counts['failed']} failed"
        )

    @contextmanager
    def start_video(self, video_name: str) -> Iterator[RenderProgress]:
        self._current_video_name = video_name
        if self._is_tty and self._progress is not None:
            self._video_task = self._progress.add_task(
                f"Rendering {video_name}", total=1.0
            )
            try:
                yield _LiveTaskProgress(self._progress, self._video_task)
            finally:
                self._progress.remove_task(self._video_task)
                self._video_task = None
                self._current_video_name = None
        else:
            self.console.print(f"[obify] rendering {video_name}")
            try:
                yield _LogProgress(self.console, video_name)
            finally:
                self._current_video_name = None

    def set_status(self, label: str) -> None:
        """Update the active video's spinner label, or log if non-TTY/no active video."""
        if (
            self._is_tty
            and self._progress is not None
            and self._video_task is not None
            and self._current_video_name is not None
        ):
            self._progress.update(
                self._video_task,
                description=f"{self._current_video_name} · {label}",
            )
        else:
            self.console.print(f"[obify] {label}")

    def video_done(self, status: str) -> None:
        """Mark a video as completed with one of: rendered, skipped, failed."""
        if status not in self._counts:
            raise ValueError(f"unknown status: {status!r}")
        self._counts[status] += 1
        if self._is_tty and self._progress is not None and self._batch_task is not None:
            self._progress.advance(self._batch_task)
        else:
            self.console.print(f"[obify]   → {status}")


class GenerateProgress:
    """Indeterminate spinner with stage labels for `obify manifest generate`.

    The Anthropic call is a single blocking request, so there is no
    determinate percentage to show. Instead we display a spinner, a
    current-stage label, and the elapsed time. Streaming-emitted updates
    (e.g. 'Claude drafting manifest (3,200 chars)') flow through
    `set_status` just like rendering progress.
    """

    def __init__(self, *, video_name: str, console: Console | None = None):
        self.video_name = video_name
        self.console = console or Console(file=sys.stderr)
        self._progress: Progress | None = None
        self._task_id = None

    def __enter__(self) -> "GenerateProgress":
        if self.console.is_terminal:
            self._progress = Progress(
                SpinnerColumn(),
                TextColumn("[bold]{task.description}"),
                TextColumn("•"),
                TimeElapsedColumn(),
                console=self.console,
                transient=False,
            )
            self._progress.__enter__()
            self._task_id = self._progress.add_task(
                f"Generating manifest for {self.video_name}", total=None,
            )
        else:
            self.console.print(f"[obify] generating manifest for {self.video_name}")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._progress is not None:
            self._progress.__exit__(exc_type, exc_val, exc_tb)

    def set_status(self, label: str) -> None:
        if self._progress is not None and self._task_id is not None:
            self._progress.update(
                self._task_id,
                description=f"{self.video_name} · {label}",
            )
        else:
            self.console.print(f"[obify] {label}")


class _LiveTaskProgress:
    """RenderProgress impl that drives a Rich task by index."""

    def __init__(self, progress: Progress, task_id):
        self._progress = progress
        self._task_id = task_id

    def update(self, fraction: float) -> None:
        # Clamp to [0,1] defensively.
        f = max(0.0, min(1.0, fraction))
        self._progress.update(self._task_id, completed=f)


class _LogProgress:
    """RenderProgress impl for non-interactive output. Logs at 25%, 50%, 75%, 100% milestones."""

    _MILESTONES = (0.25, 0.5, 0.75, 1.0)

    def __init__(self, console: Console, video_name: str):
        self._console = console
        self._video_name = video_name
        self._next = 0  # next milestone index

    def update(self, fraction: float) -> None:
        while (
            self._next < len(self._MILESTONES)
            and fraction >= self._MILESTONES[self._next]
        ):
            pct = int(self._MILESTONES[self._next] * 100)
            self._console.print(f"[obify]   {self._video_name} {pct}%")
            self._next += 1
