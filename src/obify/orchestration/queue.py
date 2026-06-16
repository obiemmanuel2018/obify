from __future__ import annotations

import inspect
import time
import traceback
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Callable, ContextManager

from obify.core.hashing import compute_input_hash, file_sha256
from obify.core.operations import write_operation_event
from obify.core.render_summary import write_render_summary
from obify.core.run_context import new_run_id, utc_now_iso
from obify.core.settings import Settings
from obify.core.quality import (
    cue_alignment_state,
    default_quality_report_path,
    inspect_output,
    write_quality_report,
)
from obify.core.render_readiness import check_render_readiness, render_readiness_error_summary
from obify.orchestration.state import (
    RenderStatus,
    VideoState,
    load_state,
    save_state,
)
from obify.planning import assert_manifest_from_current_plan
from obify.renderers.base import FakeRenderer, Renderer, RenderRequest


class JobOutcome(str, Enum):
    RENDERED = "rendered"
    SKIPPED = "skipped"
    FAILED = "failed"


@dataclass
class JobResult:
    video_dir: Path
    outcome: JobOutcome
    output_path: Path | None = None
    error: str | None = None


def _collect_asset_hashes(video_dir: Path) -> dict[str, str]:
    assets_root = video_dir / "assets"
    hashes: dict[str, str] = {}
    if not assets_root.exists():
        return hashes
    for f in sorted(assets_root.rglob("*")):
        if f.is_file():
            rel = str(f.relative_to(video_dir)).replace("\\", "/")
            hashes[rel] = file_sha256(f)
    return hashes


def _utc_now_iso() -> str:
    return utc_now_iso()


def _render_with_optional_progress(renderer, request, progress_cb):
    """Call renderer.render with progress_cb if its signature supports it.

    FFmpegRenderer.render accepts ``progress_cb=...`` (keyword-only). FakeRenderer
    does not. Avoid TypeError by inspecting the signature.
    """
    sig = inspect.signature(renderer.render)
    if "progress_cb" in sig.parameters:
        return renderer.render(request, progress_cb=progress_cb)
    return renderer.render(request)


def _renderer_allows_low_resolution_stills(renderer: Renderer) -> bool:
    return renderer.__class__.__name__ == "FFmpegRenderer"


def _allow_quality_failures_for_low_resolution_ffmpeg(renderer: Renderer, readiness) -> bool:
    if not _renderer_allows_low_resolution_stills(renderer):
        return False
    return any(
        issue.level == "warning" and "still visual is too small" in issue.message
        for issue in readiness.warnings
    )


def _render_one(
    video_dir: Path,
    renderer: Renderer,
    force: bool,
    progress: Callable[[str], ContextManager] | None = None,
    on_video_done: Callable[[str], None] | None = None,
    settings: Settings | None = None,
    status_cb: Callable[[str], None] | None = None,
    require_approved_plan: bool = False,
) -> JobResult:
    state_path = video_dir / ".state.json"
    state = load_state(state_path).recover_from_crash()
    save_state(state_path, state)
    run_id = new_run_id("render")

    try:
        manifest_path = video_dir / "manifest.yaml"
        if require_approved_plan:
            assert_manifest_from_current_plan(video_dir)
        manifest_text = manifest_path.read_text(encoding="utf-8")
        asset_hashes = _collect_asset_hashes(video_dir)
        input_hash = compute_input_hash(manifest_text, asset_hashes)
        

        if not force and state.should_skip(input_hash=input_hash):
            if on_video_done:
                on_video_done("skipped")
            return JobResult(video_dir, JobOutcome.SKIPPED,
                              output_path=video_dir / state.output_path
                              if state.output_path else None)

        save_state(state_path, state.with_status(RenderStatus.RENDERING))
        write_operation_event(
            video_dir,
            event="render.started",
            run_id=run_id,
            status="running",
            details={"force": force},
        )

        if status_cb:
            status_cb("checking render readiness")
        readiness = check_render_readiness(
            video_dir,
            settings=settings,
            status_cb=status_cb,
            strict_still_quality=not _renderer_allows_low_resolution_stills(renderer),
        )
        if not readiness.ok:
            raise RuntimeError(render_readiness_error_summary(readiness))
        assert readiness.scene_list is not None
        scene_list = readiness.scene_list
        if status_cb:
            status_cb("rendering with ffmpeg")
        output_dir = video_dir / "output"
        output_dir.mkdir(exist_ok=True)
        output_path = output_dir / f"{scene_list.slug}.mp4"

        t0 = time.monotonic()
        if progress is not None:
            with progress(video_dir.name) as rp:
                output_path = _render_with_optional_progress(renderer, RenderRequest(scene_list=scene_list, output_path=output_path, video_dir=video_dir), rp.update)
        else:
            renderer.render(RenderRequest(scene_list=scene_list, output_path=output_path, video_dir=video_dir))
        render_time = time.monotonic() - t0

        if not isinstance(renderer, FakeRenderer):
            quality = inspect_output(output_path, scene_list)
            write_quality_report(quality, default_quality_report_path(video_dir))
            if not quality.ok and not _allow_quality_failures_for_low_resolution_ffmpeg(
                renderer,
                readiness,
            ):
                failures = "; ".join(
                    f"{check.name}: {check.detail}" for check in quality.failures()
                )
                raise RuntimeError(f"output quality checks failed: {failures}")

        size = output_path.stat().st_size if output_path.exists() else 0
        new_state = state.with_render_done(
            input_hash=input_hash,
            asset_hashes=asset_hashes,
            duration_cache={},  # populated by assembler if/when caching is wired in
            output_path=str(output_path.relative_to(video_dir)).replace("\\", "/"),
            output_size_bytes=size,
            output_duration_sec=scene_list.total_duration_sec,
            render_time_sec=render_time,
            run_id=run_id,
            last_run=_utc_now_iso(),
        )
        save_state(state_path, new_state)
        summary_path = write_render_summary(
            video_dir,
            manifest_path=manifest_path,
            output_path=output_path,
            run_id=run_id,
            renderer=getattr(renderer, "renderer_name", type(renderer).__name__),
            output_size_bytes=size,
            output_duration_sec=scene_list.total_duration_sec,
            render_time_sec=render_time,
            cue_alignment=cue_alignment_state(scene_list),
        )
        write_operation_event(
            video_dir,
            event="render.completed",
            run_id=run_id,
            status="ok",
            details={
                "output_path": str(output_path.relative_to(video_dir)).replace("\\", "/"),
                "output_size_bytes": size,
                "render_time_sec": round(render_time, 3),
                "summary_path": str(summary_path.relative_to(video_dir)).replace("\\", "/"),
            },
        )
        if on_video_done:
            on_video_done("rendered")
        return JobResult(video_dir, JobOutcome.RENDERED, output_path=output_path)

    except Exception as e:
        save_state(
            state_path,
            state.with_status(
                RenderStatus.FAILED,
                last_error=f"{type(e).__name__}: {e}\n{traceback.format_exc()}",
            ),
        )
        write_operation_event(
            video_dir,
            event="render.failed",
            run_id=run_id,
            status="failed",
            details={"error": f"{type(e).__name__}: {e}"},
        )
        if on_video_done:
            on_video_done("failed")
        return JobResult(video_dir, JobOutcome.FAILED, error=str(e))


def run_videos(
    video_dirs: list[Path],
    *,
    renderer: Renderer,
    force: bool = False,
    fail_fast: bool = False,
    progress: Callable[[str], ContextManager] | None = None,
    on_video_done: Callable[[str], None] | None = None,
    settings: Settings | None = None,
    status_cb: Callable[[str], None] | None = None,
    require_approved_plan: bool = False,
) -> list[JobResult]:
    results: list[JobResult] = []
    for video_dir in video_dirs:
        result = _render_one(
            video_dir,
            renderer,
            force=force,
            progress=progress,
            on_video_done=on_video_done,
            settings=settings,
            status_cb=status_cb,
            require_approved_plan=require_approved_plan,
        )
        results.append(result)
        if fail_fast and result.outcome == JobOutcome.FAILED:
            break
    return results
