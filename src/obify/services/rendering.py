from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from obify.core.render_readiness import (
    RenderReadinessIssue,
    RenderReadinessReport,
    check_render_readiness,
)
from obify.core.settings import Settings
from obify.orchestration.queue import JobOutcome, JobResult, run_videos
from obify.renderers.base import FakeRenderer
from obify.services.projects import resolve_video_path

RendererName = Literal["fake", "ffmpeg", "hybrid"]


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
    renderer_name = renderer
    if renderer_name == "hybrid":
        from obify.presentation.review import inspect_presentation_review

        presentation = inspect_presentation_review(video_dir)
        if not presentation.ready:
            report.issues.append(
                RenderReadinessIssue(
                    "error",
                    "hybrid renderer requires prepared presentation: "
                    + "; ".join(presentation.issues),
                )
            )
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
    if normalized == "hybrid":
        from obify.renderers.ffmpeg.renderer import FFmpegRenderer
        from obify.renderers.hybrid.renderer import HybridRenderer
        from obify.renderers.remotion.renderer import RemotionRenderer

        return HybridRenderer(
            remotion=RemotionRenderer(
                workspace=settings.remotion.workspace,
                composition=settings.remotion.composition,
                concurrency=settings.remotion.concurrency,
                timeout_ms=settings.remotion.timeout_ms,
            ),
            ffmpeg=FFmpegRenderer(
                ffmpeg_exe=settings.ffmpeg.exe,
                temp_dir=settings.ffmpeg.temp_dir,
            ),
            refresh_contract=lambda video_dir: _refresh_hybrid_presentation_contract(
                video_dir,
                settings=settings,
            ),
        )
    raise ValueError(f"unknown renderer: {name!r}")


def _refresh_hybrid_presentation_contract(video_dir: Path, *, settings: Settings) -> None:
    from obify.services.presentation import refresh_presentation_contract

    try:
        refresh_presentation_contract(video_dir, settings=settings)
    except ValueError as exc:
        if "only available for profiles with an operating contract" not in str(exc):
            raise
