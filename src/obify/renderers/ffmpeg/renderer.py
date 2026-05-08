from __future__ import annotations

import subprocess
from pathlib import Path

from obify.renderers.base import RenderRequest
from obify.renderers.ffmpeg.filtergraph import build_command


class FFmpegRenderer:
    """Renderer that drives the ffmpeg CLI to produce an MP4 from a SceneList."""

    def __init__(self, ffmpeg_exe: str | None = None):
        self.ffmpeg_exe = ffmpeg_exe

    def render(self, request: RenderRequest) -> Path:
        request.output_path.parent.mkdir(parents=True, exist_ok=True)
        cmd = build_command(request.scene_list, request.output_path)
        if self.ffmpeg_exe:
            cmd[0] = self.ffmpeg_exe
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise RuntimeError(
                f"ffmpeg failed with exit {result.returncode}: {result.stderr}"
            )
        if not request.output_path.exists():
            raise RuntimeError(
                f"ffmpeg reported success but output not found: {request.output_path}"
            )
        return request.output_path
