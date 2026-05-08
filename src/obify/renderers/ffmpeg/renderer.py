from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from typing import Callable

from obify.renderers.base import RenderRequest
from obify.renderers.ffmpeg.filtergraph import build_command


ProgressCallback = Callable[[float], None]


class FFmpegRenderer:
    """Renderer that drives the ffmpeg CLI to produce an MP4 from a SceneList."""

    def __init__(self, ffmpeg_exe: str | None = None):
        self.ffmpeg_exe = ffmpeg_exe

    def render(
        self,
        request: RenderRequest,
        *,
        progress_cb: ProgressCallback | None = None,
    ) -> Path:
        request.output_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = build_command(request.scene_list, request.output_path)
        if self.ffmpeg_exe:
            cmd[0] = self.ffmpeg_exe

        if progress_cb is None:
            return self._render_buffered(cmd, request.output_path)
        return self._render_streaming(
            cmd,
            request.output_path,
            request.scene_list.total_duration_sec,
            progress_cb,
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
                        progress_cb(fraction)
                elif key == "progress" and value == "end":
                    progress_cb(1.0)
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
