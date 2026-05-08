from __future__ import annotations

import time
from pathlib import Path

from obify.renderers.base import RenderRequest
from obify.renderers.resolve import project_builder
from obify.renderers.resolve.driver import ResolveError, connect


def _select_preset_xml(output, presets_dir: Path) -> Path:
    name = f"{output.height}p_{output.codec}.xml"
    p = presets_dir / name
    if not p.exists():
        raise ResolveError(
            f"no render preset found for output {output}; expected {p}"
        )
    return p


def _add_render_job(project, output_path: Path) -> str:
    settings = {
        "TargetDir": str(output_path.parent),
        "CustomName": output_path.stem,
        "ExportVideo": True,
        "ExportAudio": True,
        "FormatWidth": project.GetSetting("timelineResolutionWidth"),
        "FormatHeight": project.GetSetting("timelineResolutionHeight"),
        "FrameRate": project.GetSetting("timelineFrameRate"),
    }
    if not project.SetRenderSettings(settings):
        raise ResolveError("SetRenderSettings returned False")
    job_id = project.AddRenderJob()
    if not job_id:
        raise ResolveError("AddRenderJob returned empty id")
    return job_id


def _poll_render(project, job_id: str, *, poll_interval: float = 2.0) -> None:
    project.StartRendering([job_id])
    while project.IsRenderingInProgress():
        time.sleep(poll_interval)
    status = project.GetRenderJobStatus(job_id) or {}
    if status.get("JobStatus") != "Complete":
        raise ResolveError(f"render job did not complete: {status}")


class ResolveRenderer:
    """Renderer that drives DaVinci Resolve."""

    def __init__(self, presets_dir: Path | None = None):
        self.presets_dir = presets_dir or (
            Path(__file__).resolve().parent / "presets"
        )

    def render(self, request: RenderRequest) -> Path:
        # Validate preset exists before launching Resolve.
        _select_preset_xml(request.scene_list.output, self.presets_dir)

        resolve = connect(launch_if_needed=True)
        built = project_builder.build(resolve, request.scene_list)

        request.output_path.parent.mkdir(parents=True, exist_ok=True)
        job_id = _add_render_job(built.project, request.output_path)
        _poll_render(built.project, job_id)

        if not request.output_path.exists():
            raise ResolveError(
                f"render reported complete but output not found: {request.output_path}"
            )
        return request.output_path
