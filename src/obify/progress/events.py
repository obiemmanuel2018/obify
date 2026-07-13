from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Literal


ProgressEventType = Literal[
    "run_started",
    "run_finished",
    "stage_started",
    "stage_finished",
    "stage_failed",
    "stage_message",
    "asset_request_started",
    "asset_request_finished",
    "asset_request_skipped",
    "asset_request_failed",
    "render_job_queued",
    "render_job_started",
    "render_job_finished",
    "render_job_failed",
    "file_written",
]


@dataclass(frozen=True)
class ProgressRunContext:
    """Stable identity for a command run shown in progress UIs."""

    command: str
    episode_id: str
    project_root: str
    production_mode: str | None = None
    stage_count: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProgressStageSnapshot:
    """Current state of one pipeline stage."""

    name: str
    title: str
    group: str
    status: Literal["pending", "running", "done", "cached", "failed", "skipped"]
    index: int | None = None
    total: int | None = None
    duration_sec: float | None = None
    detail: str | None = None
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProgressEvent:
    """A neutral progress event that can drive CLI, desktop, web, or logs."""

    event_type: ProgressEventType
    message: str
    command: str | None = None
    stage: str | None = None
    run: ProgressRunContext | None = None
    stage_snapshot: ProgressStageSnapshot | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)


def progress_event(
    event_type: ProgressEventType,
    message: str,
    *,
    command: str | None = None,
    stage: str | None = None,
    run: ProgressRunContext | None = None,
    stage_snapshot: ProgressStageSnapshot | None = None,
    metadata: dict[str, Any] | None = None,
) -> ProgressEvent:
    """Build a progress event while keeping call sites compact."""

    return ProgressEvent(
        event_type=event_type,
        message=message,
        command=command,
        stage=stage,
        run=run,
        stage_snapshot=stage_snapshot,
        metadata=dict(metadata or {}),
    )
