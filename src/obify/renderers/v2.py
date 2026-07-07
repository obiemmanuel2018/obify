"""Renderer contracts owned by the V2 production pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from obify.domain import RenderJob
from obify.progress import EventProgressReporter


@dataclass(frozen=True)
class RendererContext:
    project_root: Path
    artifacts: dict[str, Path]
    progress: EventProgressReporter | None = None

    def resolve(self, path: str) -> Path:
        candidate = Path(path)
        if candidate.is_absolute():
            return candidate
        return self.project_root / candidate


@dataclass(frozen=True)
class RenderJobRequest:
    job: RenderJob
    context: RendererContext

    @property
    def output_path(self) -> Path:
        return self.context.resolve(self.job.output_path)


@dataclass(frozen=True)
class RenderJobResult:
    job_id: str
    output_path: Path
    success: bool
    renderer: str
    message: str | None = None


class V2Renderer(Protocol):
    renderer: str

    def render_job(self, request: RenderJobRequest) -> RenderJobResult:
        """Render one planned V2 scene job."""

class FakeV2Renderer:
    """Deterministic renderer used for V2 tests and local development."""

    renderer = "fake"

    def render_job(self, request: RenderJobRequest) -> RenderJobResult:
        output_path = request.output_path
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            "\n".join(
                (
                    "FAKE_V2_RENDER",
                    f"job_id={request.job.job_id}",
                    f"renderer={request.job.renderer}",
                    f"scene_id={request.job.scene_id or ''}",
                    f"duration_sec={request.job.duration_sec}",
                    f"input_asset_ids={','.join(request.job.input_asset_ids)}",
                )
            )
            + "\n",
            encoding="utf-8",
        )
        return RenderJobResult(
            job_id=request.job.job_id,
            output_path=output_path,
            success=True,
            renderer=self.renderer,
            message="fake render completed",
        )
