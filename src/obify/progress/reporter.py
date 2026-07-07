from __future__ import annotations

from typing import Protocol

from obify.progress.events import ProgressEvent


class EventProgressReporter(Protocol):
    """Reporter boundary for progress UIs and logs."""

    def emit(self, event: ProgressEvent) -> None:
        ...


class NullEventProgressReporter:
    """No-op event reporter used when progress output is disabled."""

    def emit(self, event: ProgressEvent) -> None:
        del event
