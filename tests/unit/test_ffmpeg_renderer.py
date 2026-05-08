from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from obify.core.models import (
    AudioSettings, OutputSettings, Scene, SceneList, StillVisual,
)
from obify.renderers.base import RenderRequest
from obify.renderers.ffmpeg.renderer import FFmpegRenderer


def _scene_list(tmp_path: Path) -> SceneList:
    img = tmp_path / "img.png"; img.write_bytes(b"fake-png")
    vo = tmp_path / "vo.mp3"; vo.write_bytes(b"fake-mp3")
    scene = Scene(
        id="s1", start_sec=0.0, duration_sec=1.0,
        voiceover_path=vo,
        visual=StillVisual(path=img, ken_burns=None),
        transition_in=None,
    )
    return SceneList(
        title="T", slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=[scene],
        audio=AudioSettings(music=None, voiceover_gain_db=0.0),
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
