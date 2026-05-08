from obify.renderers.ffmpeg.renderer import FFmpegRenderer
from obify.renderers.base import Renderer


def test_ffmpeg_renderer_implements_protocol():
    r = FFmpegRenderer()
    # structural typing: Renderer is a Protocol, isinstance won't work without runtime_checkable
    assert hasattr(r, "render")
    assert callable(r.render)
