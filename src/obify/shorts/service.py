from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from obify.core.settings import Settings
from obify.orchestration.queue import JobResult, run_videos
from obify.services.projects import resolve_video_path
from obify.services.rendering import _select_renderer
from obify.shorts.manifest_builder import compile_shorts
from obify.shorts.manifest_builder import SHORTS_ROOT
from obify.shorts.models import (
    ShortsCompileResult,
    ShortsPackageResult,
    ShortsPlanResult,
    ShortsQAResult,
    ShortsStrategy,
)
from obify.shorts.package import package_shorts
from obify.shorts.planner import plan_shorts
from obify.shorts.qa import qa_shorts


RendererName = Literal["fake", "ffmpeg", "after_effects"]


@dataclass(frozen=True)
class ShortsBuildResult:
    video_dir: Path
    results: tuple[JobResult, ...]


@dataclass(frozen=True)
class ShortsCreateResult:
    plan: ShortsPlanResult
    compile: ShortsCompileResult
    build: ShortsBuildResult | None
    qa: ShortsQAResult | None
    package: ShortsPackageResult | None


def plan_project_shorts(
    project: Path,
    *,
    settings: Settings,
    count: int,
    max_duration_sec: float,
    strategy: ShortsStrategy = "deterministic",
    force: bool = False,
) -> ShortsPlanResult:
    provider = None
    if strategy == "ai":
        from obify.planning.development.providers.factory import build_story_development_provider

        provider = build_story_development_provider(settings.planning)
    return plan_shorts(
        resolve_video_path(project, settings),
        settings=settings,
        count=count,
        max_duration_sec=max_duration_sec,
        strategy=strategy,
        ai_provider=provider,
        force=force,
    )


def compile_project_shorts(
    project: Path,
    *,
    settings: Settings,
    selected: list[str] | None = None,
    force: bool = False,
) -> ShortsCompileResult:
    return compile_shorts(resolve_video_path(project, settings), selected=selected, force=force)


def build_project_shorts(
    project: Path,
    *,
    settings: Settings,
    selected: list[str] | None = None,
    renderer: RendererName | None = None,
    force: bool = False,
) -> ShortsBuildResult:
    video_dir = resolve_video_path(project, settings)
    short_dirs = _compiled_short_dirs(video_dir, selected=selected)
    renderer_name = renderer or settings.renderer.default
    selected_renderer = _select_renderer(renderer_name, settings=settings)
    results = run_videos(
        short_dirs,
        renderer=selected_renderer,
        force=force,
        settings=settings,
    )
    return ShortsBuildResult(video_dir=video_dir, results=tuple(results))


def _compiled_short_dirs(video_dir: Path, *, selected: list[str] | None) -> list[Path]:
    root = video_dir / SHORTS_ROOT
    if selected:
        dirs = [root / short_id for short_id in selected]
    else:
        dirs = sorted(path for path in root.iterdir() if path.is_dir()) if root.exists() else []
    missing = [path for path in dirs if not (path / "manifest.yaml").exists()]
    if missing:
        raise FileNotFoundError(
            "missing compiled short manifest(s): "
            + ", ".join(path.name for path in missing)
        )
    if not dirs:
        raise FileNotFoundError("no compiled shorts found")
    return dirs


def qa_project_shorts(
    project: Path,
    *,
    settings: Settings,
    selected: list[str] | None = None,
) -> ShortsQAResult:
    return qa_shorts(resolve_video_path(project, settings), settings=settings, selected=selected)


def package_project_shorts(
    project: Path,
    *,
    settings: Settings,
    selected: list[str] | None = None,
    force: bool = False,
) -> ShortsPackageResult:
    return package_shorts(resolve_video_path(project, settings), selected=selected, force=force)
