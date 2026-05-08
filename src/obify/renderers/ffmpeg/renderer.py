from __future__ import annotations

from pathlib import Path

from obify.renderers.base import RenderRequest


class FFmpegRenderer:
    """Renderer that drives the ffmpeg CLI to produce an MP4 from a SceneList."""

    def render(self, request: RenderRequest) -> Path:
        raise NotImplementedError("Implemented in Task 3.")
