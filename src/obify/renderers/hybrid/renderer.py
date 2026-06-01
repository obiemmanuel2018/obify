from __future__ import annotations

from pathlib import Path
from typing import Callable

from obify.renderers.base import RenderRequest
from obify.renderers.ffmpeg.renderer import FFmpegRenderer
from obify.presentation.review import assert_presentation_prepared
from obify.renderers.remotion.exporter import export_remotion_props, remotion_public_dir
from obify.renderers.remotion.renderer import RemotionRenderer


ProgressCallback = Callable[[float], None]


class HybridRenderer:
    """Render designed picture in Remotion, then finalize with FFmpeg audio."""

    def __init__(
        self,
        *,
        remotion: RemotionRenderer,
        ffmpeg: FFmpegRenderer,
    ):
        self.remotion = remotion
        self.ffmpeg = ffmpeg

    def render(
        self,
        request: RenderRequest,
        *,
        progress_cb: ProgressCallback | None = None,
    ) -> Path:
        video_dir = request.output_path.parent.parent
        assert_presentation_prepared(video_dir)
        cache_dir = video_dir / "cache" / "render" / "remotion"
        props_path = export_remotion_props(video_dir, request.scene_list)
        visual_master = cache_dir / "visual-master.mp4"
        self.remotion.render_visual_master(
            props_path,
            visual_master,
            public_dir=remotion_public_dir(video_dir),
        )
        return self.ffmpeg.finalize_visual_master(
            request,
            visual_master,
            progress_cb=progress_cb,
        )
