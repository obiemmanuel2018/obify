from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


RendererKind = Literal["ffmpeg", "after_effects", "remotion", "fake"]
RenderJobStatus = Literal["planned", "ready", "blocked", "rendered", "failed"]


@dataclass(frozen=True)
class RenderJob:
    """One renderer-executable unit."""

    job_id: str
    renderer: RendererKind
    scene_id: str | None
    output_path: str
    duration_sec: float
    template_assignment_id: str | None = None
    input_asset_ids: tuple[str, ...] = ()
    status: RenderJobStatus = "planned"
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RenderPlan:
    """All segment render jobs for an episode."""

    jobs: tuple[RenderJob, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AssemblyPlan:
    """Final assembly plan for rendered segments."""

    segment_paths: tuple[str, ...] = ()
    output_path: str = "dist/final.mp4"
    audio_path: str | None = None
    subtitle_path: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
