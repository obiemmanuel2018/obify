from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from obify.core.models import (
    AudioSettings, OutputSettings, Scene, SceneList, StillVisual, VisualClip,
)
from obify.renderers.base import RenderRequest
from obify.renderers.ffmpeg.renderer import FFmpegRenderer


def _scene_list(tmp_path: Path) -> SceneList:
    img = tmp_path / "img.png"; img.write_bytes(b"fake-png")
    vo = tmp_path / "vo.mp3"; vo.write_bytes(b"fake-mp3")
    scene = Scene(
        id="s1", start_sec=0.0, duration_sec=1.0,
        voiceover_path=vo,
        visuals=[VisualClip(visual=StillVisual(path=img, ken_burns=None), duration_sec=None)],
        transition_in=None,
    )
    return SceneList(
        title="T", slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=[scene],
        audio=AudioSettings(music=[], voiceover_gain_db=0.0),
        intro=None, outro=None,
    )


def test_renderer_invokes_ffmpeg_with_built_command(tmp_path: Path):
    out = tmp_path / "out" / "v.mp4"
    sl = _scene_list(tmp_path)
    req = RenderRequest(scene_list=sl, output_path=out)

    with patch("obify.renderers.ffmpeg.renderer.subprocess.run") as run:
        # The renderer creates the output dir; simulate ffmpeg writing the file.
        def fake_run(cmd, *a, **kw):
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"\x00" * 2048)
            return MagicMock(returncode=0, stderr="")
        run.side_effect = fake_run

        result = FFmpegRenderer().render(req)

    assert result == out
    assert out.exists() and out.stat().st_size > 1024
    cmd = run.call_args.args[0]
    assert cmd[0] == "ffmpeg"
    assert str(out) in cmd or out.as_posix() in cmd


def test_renderer_raises_on_nonzero_exit(tmp_path: Path):
    out = tmp_path / "out" / "v.mp4"
    sl = _scene_list(tmp_path)
    req = RenderRequest(scene_list=sl, output_path=out)

    with patch("obify.renderers.ffmpeg.renderer.subprocess.run") as run:
        run.return_value = MagicMock(returncode=1, stderr="bad input")
        with pytest.raises(RuntimeError, match="(?i)ffmpeg.*bad input"):
            FFmpegRenderer().render(req)


def test_renderer_uses_custom_ffmpeg_exe(tmp_path: Path):
    out = tmp_path / "out" / "v.mp4"
    sl = _scene_list(tmp_path)
    req = RenderRequest(scene_list=sl, output_path=out)
    with patch("obify.renderers.ffmpeg.renderer.subprocess.run") as run:
        def fake_run(cmd, *a, **kw):
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"\x00" * 2048)
            return MagicMock(returncode=0, stderr="")
        run.side_effect = fake_run
        FFmpegRenderer(ffmpeg_exe="C:/custom/ffmpeg.exe").render(req)
    cmd = run.call_args.args[0]
    assert cmd[0] == "C:/custom/ffmpeg.exe"


import io


def test_render_streaming_calls_progress_callback(tmp_path: Path):
    """When progress_cb is set, render() uses Popen and forwards progress fractions."""
    out = tmp_path / "out" / "v.mp4"
    sl = _scene_list(tmp_path)  # total_duration_sec = 1.0
    req = RenderRequest(scene_list=sl, output_path=out)

    progress_lines = (
        "frame=15\n"
        "out_time_us=500000\n"   # 0.5s of 1.0s = 50%
        "progress=continue\n"
        "frame=30\n"
        "out_time_us=1000000\n"  # 1.0s of 1.0s = 100%
        "progress=end\n"
    )
    fake_stdout = io.StringIO(progress_lines)
    fake_stderr = io.StringIO("")

    fractions: list[float] = []

    class FakeProc:
        returncode = 0
        stdout = fake_stdout
        stderr = fake_stderr
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def wait(self): pass

    with patch("obify.renderers.ffmpeg.renderer.subprocess.Popen") as popen:
        popen.return_value = FakeProc()
        # Simulate ffmpeg producing the file.
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"\x00" * 2048)

        FFmpegRenderer().render(req, progress_cb=fractions.append)

    # Should have been called with at least 0.5 and 1.0
    assert any(abs(f - 0.5) < 0.01 for f in fractions), f"expected 0.5, got {fractions}"
    assert fractions[-1] == 1.0


def test_render_streaming_propagates_stderr_on_failure(tmp_path: Path):
    """Nonzero exit code raises RuntimeError with stderr content included."""
    out = tmp_path / "out" / "v.mp4"
    sl = _scene_list(tmp_path)
    req = RenderRequest(scene_list=sl, output_path=out)

    fake_stdout = io.StringIO("progress=end\n")
    fake_stderr = io.StringIO("fatal: filter graph syntax error\n")

    class FakeProc:
        returncode = 1
        stdout = fake_stdout
        stderr = fake_stderr
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def wait(self): pass

    with patch("obify.renderers.ffmpeg.renderer.subprocess.Popen") as popen:
        popen.return_value = FakeProc()
        with pytest.raises(RuntimeError, match="filter graph syntax error"):
            FFmpegRenderer().render(req, progress_cb=lambda f: None)


def test_render_buffered_path_unchanged_when_no_callback(tmp_path: Path):
    """Without progress_cb, render() uses subprocess.run and DOES NOT add -progress flags."""
    out = tmp_path / "out" / "v.mp4"
    sl = _scene_list(tmp_path)
    req = RenderRequest(scene_list=sl, output_path=out)

    with patch("obify.renderers.ffmpeg.renderer.subprocess.run") as run:
        def fake_run(cmd, *a, **kw):
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"\x00" * 2048)
            return MagicMock(returncode=0, stderr="")
        run.side_effect = fake_run

        FFmpegRenderer().render(req)

    cmd = run.call_args.args[0]
    assert "-progress" not in cmd
    assert "-nostats" not in cmd
