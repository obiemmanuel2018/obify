from __future__ import annotations

import inspect
import time
import traceback
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Callable, ContextManager

from obify.core.assembler import assemble
from obify.core.hashing import compute_input_hash, file_sha256
from obify.core.settings import Settings
from obify.core.quality import inspect_output
from obify.orchestration.state import (
    RenderStatus,
    VideoState,
    load_state,
    save_state,
)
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
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _render_with_optional_progress(renderer, request, progress_cb):
    """Call renderer.render with progress_cb if its signature supports it.

    FFmpegRenderer.render accepts ``progress_cb=...`` (keyword-only). FakeRenderer
    does not. Avoid TypeError by inspecting the signature.
    """
    sig = inspect.signature(renderer.render)
    if "progress_cb" in sig.parameters:
        return renderer.render(request, progress_cb=progress_cb)
    return renderer.render(request)


def _render_one(
    video_dir: Path,
    renderer: Renderer,
    force: bool,
    progress: Callable[[str], ContextManager] | None = None,
    on_video_done: Callable[[str], None] | None = None,
    settings: Settings | None = None,
    status_cb: Callable[[str], None] | None = None,
) -> JobResult:
    state_path = video_dir / ".state.json"
    state = load_state(state_path).recover_from_crash()
    save_state(state_path, state)

    try:
        manifest_path = video_dir / "manifest.yaml"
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

        if status_cb:
            status_cb("loading manifest and assembling scenes")
        scene_list = assemble(manifest_path, settings=settings, status_cb=status_cb)
        if status_cb:
            status_cb("rendering with ffmpeg")
        output_dir = video_dir / "output"
        output_dir.mkdir(exist_ok=True)
        output_path = output_dir / f"{scene_list.slug}.mp4"

        t0 = time.monotonic()
        if progress is not None:
            with progress(video_dir.name) as rp:
                output_path = _render_with_optional_progress(renderer, RenderRequest(scene_list=scene_list, output_path=output_path), rp.update)
        else:
            renderer.render(RenderRequest(scene_list=scene_list, output_path=output_path))
        render_time = time.monotonic() - t0

        if not isinstance(renderer, FakeRenderer):
            quality = inspect_output(output_path, scene_list)
            if not quality.ok:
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
            last_run=_utc_now_iso(),
        )
        save_state(state_path, new_state)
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
        )
        results.append(result)
        if fail_fast and result.outcome == JobOutcome.FAILED:
            break
    return results
