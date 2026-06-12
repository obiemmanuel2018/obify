from __future__ import annotations

import subprocess
import sys
import tempfile
import threading
from dataclasses import replace
from pathlib import Path
from typing import Callable

from obify.core.timeline_compiler import timeline_from_scene_list
from obify.renderers.base import RenderRequest
from obify.renderers.ffmpeg.filtergraph import (
    _all_scenes,
    build_chunked_stitch_command,
    build_command,
    build_scene_video_command,
    should_render_chunked,
)


ProgressCallback = Callable[[float], None]
HARDWARE_H264_ENCODERS = ("h264_nvenc", "h264_qsv", "h264_amf")
_ENCODER_CACHE: dict[str, str] = {}


class FFmpegRenderer:
    """Renderer that drives the ffmpeg CLI to produce an MP4 from a SceneList."""

    def __init__(self, ffmpeg_exe: str | None = None, temp_dir: Path | None = None):
        self.ffmpeg_exe = ffmpeg_exe
        self.temp_dir = temp_dir

    def render(
        self,
        request: RenderRequest,
        *,
        progress_cb: ProgressCallback | None = None,
        intermediate: bool = False,
    ) -> Path:
        request.output_path.parent.mkdir(parents=True, exist_ok=True)
        if should_render_chunked(request.scene_list):
            return self._render_chunked(
                request,
                progress_cb=progress_cb,
                intermediate=intermediate,
            )

        timeline = timeline_from_scene_list(request.scene_list)
        h264_encoder = _preferred_h264_encoder(self.ffmpeg_exe)
        cmd = build_command(
            request.scene_list,
            request.output_path,
            timeline=timeline,
            h264_encoder=h264_encoder,
            intermediate=intermediate,
        )
        if self.ffmpeg_exe:
            cmd[0] = self.ffmpeg_exe

        try:
            return self._render_command(
                cmd,
                request.output_path,
                total_duration_sec=request.scene_list.total_duration_sec,
                progress_cb=progress_cb,
            )
        except RuntimeError as exc:
            if h264_encoder != "libx264" and _looks_like_hardware_encoder_error(str(exc)):
                request.output_path.unlink(missing_ok=True)
                cpu_cmd = build_command(
                    request.scene_list,
                    request.output_path,
                    timeline=timeline,
                    h264_encoder="libx264",
                    intermediate=intermediate,
                )
                if self.ffmpeg_exe:
                    cpu_cmd[0] = self.ffmpeg_exe
                return self._render_command(
                    cpu_cmd,
                    request.output_path,
                    total_duration_sec=request.scene_list.total_duration_sec,
                    progress_cb=progress_cb,
                )
            if not _looks_like_ffmpeg_memory_error(str(exc)):
                raise
            return self._render_chunked(
                request,
                progress_cb=progress_cb,
                intermediate=intermediate,
            )

    def _render_command(
        self,
        cmd: list[str],
        output_path: Path,
        *,
        total_duration_sec: float,
        progress_cb: ProgressCallback | None,
        preservation_dir: Path | None = None,
        preservation_label: str | None = None,
    ) -> Path:
        cmd, script_path = _externalize_filter_complex(cmd, temp_dir=self.temp_dir)
        try:
            if progress_cb is None:
                return self._render_buffered(cmd, output_path)
            return self._render_streaming(
                cmd,
                output_path,
                total_duration_sec,
                progress_cb,
            )
        except Exception:
            if script_path is not None and script_path.exists():
                kept_dir = preservation_dir if preservation_dir is not None else output_path.parent
                label = preservation_label or output_path.stem
                kept = kept_dir / f"{label}.failed.ffgraph"
                try:
                    kept_dir.mkdir(parents=True, exist_ok=True)
                    import shutil
                    shutil.copy2(script_path, kept)
                    sys.stderr.write(
                        f"[obify] preserved filter graph at: {kept}\n"
                    )
                except OSError:
                    pass
            raise
        finally:
            if script_path is not None:
                script_path.unlink(missing_ok=True)

    def _render_chunked(
        self,
        request: RenderRequest,
        *,
        progress_cb: ProgressCallback | None,
        intermediate: bool = False,
    ) -> Path:
        timeline = timeline_from_scene_list(request.scene_list)
        all_scenes = _all_scenes(request.scene_list)
        # Chunk outputs live in a temp dir that vanishes on exit; preserve
        # any failed filter graphs in the stable final-output directory so
        # the user can inspect them after a mid-render failure.
        preservation_dir = request.output_path.parent
        final_stem = request.output_path.stem
        if self.temp_dir is not None:
            self.temp_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="obify_chunks_", dir=self.temp_dir) as tmp:
            tmp_dir = Path(tmp)
            chunk_paths: list[Path] = []
            chunk_weight = 0.85
            per_chunk = chunk_weight / max(1, len(all_scenes))

            for idx, scene in enumerate(all_scenes):
                chunk_path = tmp_dir / f"scene_{idx:03d}.mkv"
                cmd = build_scene_video_command(scene, request.scene_list.output, chunk_path)
                if self.ffmpeg_exe:
                    cmd[0] = self.ffmpeg_exe
                base = idx * per_chunk
                cb = (
                    (lambda fraction, base=base: _safe_progress(
                        progress_cb, base + fraction * per_chunk
                    ))
                    if progress_cb is not None else None
                )
                preservation_label = f"{final_stem}.scene_{idx:03d}"
                try:
                    self._render_command(
                        cmd,
                        chunk_path,
                        total_duration_sec=scene.duration_sec,
                        progress_cb=cb,
                        preservation_dir=preservation_dir,
                        preservation_label=preservation_label,
                    )
                except RuntimeError as exc:
                    if (
                        request.scene_list.output.ken_burns_quality != "premium"
                        or not _looks_like_ffmpeg_memory_error(str(exc))
                    ):
                        raise
                    standard_output = replace(
                        request.scene_list.output,
                        ken_burns_quality="standard",
                    )
                    retry_cmd = build_scene_video_command(scene, standard_output, chunk_path)
                    if self.ffmpeg_exe:
                        retry_cmd[0] = self.ffmpeg_exe
                    self._render_command(
                        retry_cmd,
                        chunk_path,
                        total_duration_sec=scene.duration_sec,
                        progress_cb=cb,
                        preservation_dir=preservation_dir,
                        preservation_label=f"{preservation_label}.retry",
                    )
                chunk_paths.append(chunk_path)

            final_cmd = build_chunked_stitch_command(
                request.scene_list,
                chunk_paths,
                request.output_path,
                timeline=timeline,
                h264_encoder=_preferred_h264_encoder(self.ffmpeg_exe),
                intermediate=intermediate,
            )
            if self.ffmpeg_exe:
                final_cmd[0] = self.ffmpeg_exe
            final_cb = (
                (lambda fraction: _safe_progress(
                    progress_cb, chunk_weight + fraction * (1.0 - chunk_weight)
                ))
                if progress_cb is not None else None
            )
            try:
                return self._render_command(
                    final_cmd,
                    request.output_path,
                    total_duration_sec=request.scene_list.total_duration_sec,
                    progress_cb=final_cb,
                    preservation_dir=preservation_dir,
                    preservation_label=f"{final_stem}.stitch",
                )
            except RuntimeError as exc:
                if "-c:v" not in final_cmd or final_cmd[final_cmd.index("-c:v") + 1] == "libx264":
                    raise
                if not _looks_like_hardware_encoder_error(str(exc)):
                    raise
                request.output_path.unlink(missing_ok=True)
                cpu_final_cmd = build_chunked_stitch_command(
                    request.scene_list,
                    chunk_paths,
                    request.output_path,
                    timeline=timeline,
                    h264_encoder="libx264",
                    intermediate=intermediate,
                )
                if self.ffmpeg_exe:
                    cpu_final_cmd[0] = self.ffmpeg_exe
                return self._render_command(
                    cpu_final_cmd,
                    request.output_path,
                    total_duration_sec=request.scene_list.total_duration_sec,
                    progress_cb=final_cb,
                    preservation_dir=preservation_dir,
                    preservation_label=f"{final_stem}.stitch.cpu_retry",
                )

    def _render_buffered(self, cmd: list[str], output_path: Path) -> Path:
        """Original codepath: subprocess.run, capture all output, return on exit."""
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(
                f"ffmpeg failed with exit {result.returncode}: {result.stderr}"
            )
        if not output_path.exists():
            raise RuntimeError(
                f"ffmpeg reported success but output not found: {output_path}"
            )
        return output_path

    def _render_streaming(
        self,
        cmd: list[str],
        output_path: Path,
        total_duration_sec: float,
        progress_cb: ProgressCallback,
    ) -> Path:
        """Streaming codepath: Popen + parse -progress stream + drain stderr."""
        cmd = cmd + ["-progress", "pipe:1", "-nostats"]

        with subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        ) as proc:
            stderr_buf: list[str] = []
            stderr_thread = threading.Thread(
                target=_drain_stream,
                args=(proc.stderr, stderr_buf),
                daemon=True,
            )
            stderr_thread.start()

            assert proc.stdout is not None
            for line in proc.stdout:
                key, _, value = line.strip().partition("=")
                if key == "out_time_us":
                    try:
                        seconds = int(value) / 1_000_000.0
                    except ValueError:
                        continue
                    if total_duration_sec > 0:
                        fraction = max(0.0, min(1.0, seconds / total_duration_sec))
                        _safe_progress(progress_cb, fraction)
                elif key == "progress" and value == "end":
                    _safe_progress(progress_cb, 1.0)
                    break

            # Drain remaining stdout and join stderr-drain thread.
            for _ in proc.stdout:
                pass
            proc.wait()
            stderr_thread.join(timeout=1.0)

        stderr_text = "".join(stderr_buf)

        if proc.returncode != 0:
            raise RuntimeError(
                f"ffmpeg failed with exit {proc.returncode}: {stderr_text}"
            )
        if not output_path.exists():
            raise RuntimeError(
                f"ffmpeg reported success but output not found: {output_path}"
            )
        return output_path


def _drain_stream(stream, buffer: list[str]) -> None:
    """Read all lines from `stream` into `buffer`. Used in a daemon thread."""
    for line in stream:
        buffer.append(line)


def _safe_progress(progress_cb: ProgressCallback, fraction: float) -> None:
    """Best-effort progress reporting; rendering must not depend on UI output."""
    try:
        progress_cb(fraction)
    except Exception:
        pass


def _looks_like_ffmpeg_memory_error(message: str) -> bool:
    lowered = message.lower()
    return (
        "malloc" in lowered
        or "cannot allocate memory" in lowered
        or "not enough memory" in lowered
        or "error while opening encoder" in lowered
    )


def _looks_like_hardware_encoder_error(message: str) -> bool:
    lowered = message.lower()
    return (
        "nvenc" in lowered
        or "qsv" in lowered
        or "amf" in lowered
        or "hardware" in lowered
        or "no capable devices found" in lowered
        or "cannot load" in lowered
        or "device creation failed" in lowered
        or "error initializing output stream" in lowered
        or "error while opening encoder" in lowered
    )


def _preferred_h264_encoder(ffmpeg_exe: str | None = None) -> str:
    exe = ffmpeg_exe or "ffmpeg"
    if exe in _ENCODER_CACHE:
        return _ENCODER_CACHE[exe]
    for encoder in HARDWARE_H264_ENCODERS:
        if _encoder_smoke_test(exe, encoder):
            _ENCODER_CACHE[exe] = encoder
            return encoder
    _ENCODER_CACHE[exe] = "libx264"
    return "libx264"


def _encoder_smoke_test(ffmpeg_exe: str, encoder: str) -> bool:
    cmd = [
        ffmpeg_exe,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=64x64:r=1:d=0.1",
        "-frames:v",
        "1",
        "-c:v",
        encoder,
        "-f",
        "null",
        "-",
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


def _externalize_filter_complex(
    cmd: list[str],
    *,
    temp_dir: Path | None = None,
) -> tuple[list[str], Path | None]:
    """Move a large filtergraph into a script file.

    Windows has a much lower process command-line length limit than Linux/macOS.
    Real episodes can produce very large filtergraphs because every visual,
    transition, title, caption, music cue, and style pass becomes part of one
    `-filter_complex` argument. The generic `-/<option>` syntax tells ffmpeg
    to read the option's value from a file, keeping the launched command short
    while preserving the exact graph. (Replaces the legacy
    `-filter_complex_script` flag, which newer ffmpeg builds — 2026+ — emit a
    deprecation warning for and parse incorrectly in some configurations.)
    """
    try:
        idx = cmd.index("-filter_complex")
    except ValueError:
        return cmd, None
    if idx + 1 >= len(cmd):
        return cmd, None

    graph = cmd[idx + 1]
    if temp_dir is not None:
        temp_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w",
        suffix=".ffgraph",
        prefix="obify_",
        encoding="utf-8",
        dir=temp_dir,
        delete=False,
    ) as fh:
        fh.write(graph)
        script_path = Path(fh.name)

    new_cmd = [*cmd[:idx], "-/filter_complex", script_path.as_posix(), *cmd[idx + 2:]]
    return new_cmd, script_path
