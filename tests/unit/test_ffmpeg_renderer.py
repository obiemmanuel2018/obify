from obify.renderers.ffmpeg.renderer import FFmpegRenderer


def test_ffmpeg_renderer_implements_protocol():
    # Renderer is a Protocol; isinstance() won't match unless it's @runtime_checkable.
    # Verify the structural contract instead.
    r = FFmpegRenderer()
    assert hasattr(r, "render")
    assert callable(r.render)
