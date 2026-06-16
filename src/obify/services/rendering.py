from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from obify.core.render_readiness import (
    RenderReadinessReport,
    check_render_readiness,
)
from obify.core.settings import Settings
from obify.orchestration.queue import JobOutcome, JobResult, run_videos
from obify.renderers.base import FakeRenderer
from obify.services.projects import resolve_video_path

RendererName = Literal["fake", "ffmpeg", "after_effects"]


@dataclass(frozen=True)
class RenderReadinessResult:
    video_dir: Path
    report: RenderReadinessReport


@dataclass(frozen=True)
class VideoBuildResult:
    video_dir: Path
    renderer: RendererName
    result: JobResult


def inspect_render_readiness(
    project: Path,
    *,
    settings: Settings,
    renderer: RendererName | None = None,
) -> RenderReadinessResult:
    video_dir = _resolve_render_project(project, settings=settings)
    report = check_render_readiness(video_dir, settings=settings)
    del renderer
    return RenderReadinessResult(video_dir=video_dir, report=report)


def build_video(
    project: Path,
    *,
    settings: Settings,
    renderer: RendererName | None = None,
    force: bool = False,
    allow_unapproved_plan: bool = False,
) -> VideoBuildResult:
    video_dir = _resolve_render_project(project, settings=settings)
    renderer_name = renderer or settings.renderer.default
    selected_renderer = _select_renderer(renderer_name, settings=settings)
    result = run_videos(
        [video_dir],
        renderer=selected_renderer,
        force=force,
        settings=settings,
        require_approved_plan=not allow_unapproved_plan,
    )[0]
    if result.outcome == JobOutcome.FAILED:
        raise RuntimeError(result.error or "render failed")
    return VideoBuildResult(
        video_dir=video_dir,
        renderer=renderer_name,  # type: ignore[arg-type]
        result=result,
    )


def render_readiness_summary(report: RenderReadinessReport) -> dict:
    scene_list = report.scene_list
    return {
        "ready": report.ok,
        "output_path": report.output_path,
        "scene_count": len(scene_list.scenes) if scene_list is not None else 0,
        "duration_sec": scene_list.total_duration_sec if scene_list is not None else 0.0,
        "errors": report.errors,
        "warnings": report.warnings,
        "issues": report.issues,
    }


def _resolve_render_project(project: Path, *, settings: Settings) -> Path:
    video_dir = resolve_video_path(project, settings)
    manifest_path = video_dir / "manifest.yaml"
    if not manifest_path.exists():
        raise FileNotFoundError(f"manifest not found: {manifest_path}")
    return video_dir


def _select_renderer(name: str, *, settings: Settings):
    normalized = name.lower()
    if normalized == "fake":
        return FakeRenderer()
    if normalized == "ffmpeg":
        from obify.renderers.ffmpeg.renderer import FFmpegRenderer

        return FFmpegRenderer(
            ffmpeg_exe=settings.ffmpeg.exe,
            temp_dir=settings.ffmpeg.temp_dir,
        )
    if normalized == "after_effects":
        from obify.renderers.after_effects.renderer import AfterEffectsRenderer

        return AfterEffectsRenderer(
            app_exe=settings.after_effects.app_exe,
            aerender_exe=settings.after_effects.aerender_exe,
            templates_dir=settings.after_effects.templates_dir,
            content_root=settings.content_root,
            template=settings.after_effects.template,
            render_mode=settings.after_effects.render_mode,
            allow_title_fallback=settings.after_effects.allow_title_fallback,
            optional_overlay_passes=settings.after_effects.optional_overlay_passes,
            ffmpeg_exe=settings.ffmpeg.exe,
            ffmpeg_temp_dir=settings.ffmpeg.temp_dir,
            require_smoke_render=settings.after_effects.require_smoke_render,
        )
    raise ValueError(f"unknown renderer: {name!r}")
