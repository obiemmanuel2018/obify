from __future__ import annotations

from pathlib import Path
from typing import Callable

from obify.renderers.base import RenderRequest
from obify.renderers.ffmpeg.renderer import FFmpegRenderer
from obify.presentation.review import assert_presentation_prepared
from obify.renderers.remotion.exporter import export_remotion_props, remotion_public_dir
from obify.renderers.remotion.renderer import RemotionRenderer


ProgressCallback = Callable[[float], None]
ContractRefreshCallback = Callable[[Path], None]


class HybridRenderer:
    """Render designed picture in Remotion, then finalize with FFmpeg audio."""

    def __init__(
        self,
        *,
        remotion: RemotionRenderer,
        ffmpeg: FFmpegRenderer,
        refresh_contract: ContractRefreshCallback | None = None,
    ):
        self.remotion = remotion
        self.ffmpeg = ffmpeg
        self.refresh_contract = refresh_contract

    def render(
        self,
        request: RenderRequest,
        *,
        progress_cb: ProgressCallback | None = None,
    ) -> Path:
        video_dir = request.video_dir or request.output_path.parent.parent
        assert_presentation_prepared(video_dir)
        if self.refresh_contract is not None:
            self.refresh_contract(video_dir)
        cache_dir = video_dir / "cache" / "render" / "remotion"
        if request.scope_id is not None:
            cache_dir = cache_dir / "scenes" / request.scope_id
        public_dir = remotion_public_dir(video_dir, request.scene_list)
        props_path = export_remotion_props(
            video_dir,
            request.scene_list,
            output_path=cache_dir / "props.json",
            public_dir=public_dir,
        )
        visual_master = cache_dir / "visual-master.mp4"
        remotion_progress = (
            (lambda fraction: _safe_progress(progress_cb, fraction * 0.85))
            if progress_cb is not None
            else None
        )
        self.remotion.render_visual_master(
            props_path,
            visual_master,
            public_dir=public_dir,
            progress_cb=remotion_progress,
        )
        if progress_cb is not None:
            _safe_progress(progress_cb, 0.85)
        ffmpeg_progress = (
            (lambda fraction: _safe_progress(progress_cb, 0.85 + fraction * 0.15))
            if progress_cb is not None
            else None
        )
        return self.ffmpeg.finalize_visual_master(
            request,
            visual_master,
            progress_cb=ffmpeg_progress,
        )


def _safe_progress(progress_cb: ProgressCallback, fraction: float) -> None:
    try:
        progress_cb(max(0.0, min(1.0, fraction)))
    except Exception:
        pass
