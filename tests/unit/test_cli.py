from pathlib import Path
import shutil
import yaml
import pytest
from click.testing import CliRunner
from unittest.mock import patch

from obify.cli.main import cli
from obify.renderers.base import FakeRenderer


def _make_video(base: Path, slug: str = "v") -> Path:
    d = base / slug
    (d / "assets" / "voiceover").mkdir(parents=True)
    (d / "assets" / "stills").mkdir(parents=True)
    (d / "assets" / "voiceover" / "vo.mp3").write_bytes(b"x")
    (d / "assets" / "stills" / "img.png").write_bytes(b"x")
    (d / "manifest.yaml").write_text(yaml.safe_dump({
        "version": 1,
        "title": slug, "slug": slug,
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {"id": "s1",
             "voiceover": "assets/voiceover/vo.mp3",
             "visual": {"type": "still", "path": "assets/stills/img.png"}},
        ],
    }))
    return d


@pytest.fixture
def stub_duration(monkeypatch):
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 2.0)


def test_validate_command_succeeds(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    runner = CliRunner()
    result = runner.invoke(cli, ["validate", str(v)])
    assert result.exit_code == 0, result.output
    assert "OK" in result.output or "valid" in result.output.lower()


def test_validate_command_fails_on_missing_asset(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    (v / "assets" / "voiceover" / "vo.mp3").unlink()
    runner = CliRunner()
    result = runner.invoke(cli, ["validate", str(v)])
    assert result.exit_code != 0
    assert "not found" in result.output.lower() or "error" in result.output.lower()


def test_build_command_with_fake_renderer(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    runner = CliRunner()
    result = runner.invoke(cli, ["build", str(v), "--renderer", "fake"])
    assert result.exit_code == 0, result.output
    assert (v / "output" / "v.mp4").exists()
    assert "rendered" in result.output.lower()


def test_build_command_skips_on_repeat(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    runner = CliRunner()
    runner.invoke(cli, ["build", str(v), "--renderer", "fake"])
    result = runner.invoke(cli, ["build", str(v), "--renderer", "fake"])
    assert "skipped" in result.output.lower()


def test_build_command_force_rerenders(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    runner = CliRunner()
    runner.invoke(cli, ["build", str(v), "--renderer", "fake"])
    result = runner.invoke(cli, ["build", str(v), "--renderer", "fake", "--force"])
    assert "rendered" in result.output.lower()


def _make_channel(base: Path, slugs: list[str]) -> Path:
    channel = base / "horror-stories"
    (channel / "videos").mkdir(parents=True)
    for slug in slugs:
        _make_video(channel / "videos", slug)
    return channel


def test_batch_command_renders_all_videos(tmp_path: Path, stub_duration):
    channel = _make_channel(tmp_path, ["video-a", "video-b"])
    runner = CliRunner()
    result = runner.invoke(cli, ["batch", str(channel), "--renderer", "fake"])
    assert result.exit_code == 0, result.output
    assert (channel / "videos" / "video-a" / "output" / "video-a.mp4").exists()
    assert (channel / "videos" / "video-b" / "output" / "video-b.mp4").exists()


def test_batch_continues_on_error(tmp_path: Path, stub_duration):
    channel = _make_channel(tmp_path, ["video-a", "video-b"])
    (channel / "videos" / "video-a" / "manifest.yaml").write_text("garbage")
    runner = CliRunner()
    result = runner.invoke(cli, ["batch", str(channel), "--renderer", "fake"])
    assert "failed" in result.output.lower()
    assert (channel / "videos" / "video-b" / "output" / "video-b.mp4").exists()


def test_list_shows_status(tmp_path: Path, stub_duration):
    channel = _make_channel(tmp_path, ["video-a", "video-b"])
    runner = CliRunner()
    runner.invoke(cli, ["build", str(channel / "videos" / "video-a"), "--renderer", "fake"])
    result = runner.invoke(cli, ["list", str(channel)])
    assert result.exit_code == 0
    assert "video-a" in result.output
    assert "video-b" in result.output
    assert "done" in result.output.lower()
    assert "never_run" in result.output.lower()


def test_doctor_reports_ffprobe(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/ffprobe" if name == "ffprobe" else None)
    runner = CliRunner()
    result = runner.invoke(cli, ["doctor"])
    assert "ffprobe" in result.output.lower()


def test_doctor_fails_when_ffprobe_missing(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)
    runner = CliRunner()
    result = runner.invoke(cli, ["doctor"])
    assert result.exit_code != 0
    assert "ffprobe" in result.output.lower()


def test_build_default_renderer_is_ffmpeg(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    with patch("obify.cli.main._select_renderer") as sel:
        sel.return_value = FakeRenderer()
        runner = CliRunner()
        runner.invoke(cli, ["build", str(v)])
        sel.assert_called_once_with("ffmpeg", ffmpeg_exe=None)


def test_doctor_checks_ffmpeg_on_path():
    runner = CliRunner()
    with patch("obify.cli.main.shutil.which") as which:
        which.side_effect = lambda name: {
            "ffprobe": "/usr/bin/ffprobe", "ffmpeg": None,
        }.get(name)
        result = runner.invoke(cli, ["doctor"])
    assert result.exit_code == 1
    assert "ffmpeg" in result.output.lower()


def test_renderer_default_from_settings(tmp_path: Path, stub_duration):
    s = tmp_path / "obify.yaml"
    s.write_text("renderer:\n  default: fake\n", encoding="utf-8")
    video_dir = _make_video(tmp_path)
    runner = CliRunner()
    with patch("obify.cli.main._select_renderer") as sel:
        sel.return_value = FakeRenderer()
        runner.invoke(cli, ["--settings", str(s), "build", str(video_dir)])
    sel.assert_called_once()
    assert sel.call_args.args[0] == "fake"


def test_ffmpeg_exe_from_settings_passed_to_renderer(tmp_path: Path, stub_duration):
    s = tmp_path / "obify.yaml"
    s.write_text("ffmpeg:\n  exe: C:/custom/ffmpeg.exe\n", encoding="utf-8")
    video_dir = _make_video(tmp_path)
    runner = CliRunner()
    with patch("obify.cli.main._select_renderer") as sel:
        sel.return_value = FakeRenderer()
        runner.invoke(cli, ["--settings", str(s), "build", str(video_dir)])
    sel.assert_called_once()
    assert sel.call_args.kwargs.get("ffmpeg_exe") == "C:/custom/ffmpeg.exe"


def test_cli_loads_settings_from_flag(tmp_path: Path):
    s = tmp_path / "obify.yaml"
    s.write_text("renderer:\n  default: fake\n", encoding="utf-8")
    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(s), "doctor"])
    assert result.exit_code == 0


def test_cli_rejects_malformed_settings(tmp_path: Path):
    s = tmp_path / "obify.yaml"
    s.write_text("- not a mapping\n", encoding="utf-8")
    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(s), "doctor"])
    assert result.exit_code != 0
    assert "mapping" in result.output.lower()


def test_content_root_resolves_channel_relative_path(tmp_path: Path, stub_duration):
    content = tmp_path / "content"
    video_dir = content / "channels" / "horror" / "2026-05-08-test"
    _make_video(video_dir.parent, slug="2026-05-08-test")
    s = tmp_path / "obify.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")
    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(s), "validate", "horror/2026-05-08-test"])
    assert result.exit_code == 0, result.output


# ---------------------------------------------------------------------------
# Progress wiring tests
# ---------------------------------------------------------------------------


class _RP_stub:
    def update(self, f: float) -> None:
        pass


def _make_channel_with_videos(base: Path, count: int) -> Path:
    channel = base / "test-channel"
    (channel / "videos").mkdir(parents=True)
    for i in range(count):
        _make_video(channel / "videos", slug=f"video-{i:02d}")
    return channel


def test_build_uses_build_progress(tmp_path: Path, stub_duration):
    """build should construct a BuildProgress around the render."""
    video_dir = _make_video(tmp_path)
    runner = CliRunner()
    with patch("obify.cli.main.BuildProgress") as bp:
        bp.return_value.__enter__ = lambda self: _RP_stub()
        bp.return_value.__exit__ = lambda self, *a: None
        result = runner.invoke(cli, ["build", "--renderer", "fake", str(video_dir)])
    assert bp.called
    assert result.exit_code == 0, result.output


def test_batch_uses_batch_progress(tmp_path: Path, stub_duration):
    """batch should construct a BatchProgress around the loop."""
    from contextlib import contextmanager

    channel = _make_channel_with_videos(tmp_path, count=2)
    runner = CliRunner()
    with patch("obify.cli.main.BatchProgress") as bp:
        # bp instance returned by BatchProgress(...)
        bp_instance = bp.return_value
        bp_instance.__enter__ = lambda self: self
        bp_instance.__exit__ = lambda self, *a: None
        bp_instance.video_done = lambda status: None

        @contextmanager
        def _stub_start_video(name):
            yield _RP_stub()

        bp_instance.start_video = _stub_start_video

        result = runner.invoke(cli, ["batch", "--renderer", "fake", str(channel)])
    assert bp.called
    bp.assert_called_once()
    assert bp.call_args.kwargs.get("total_videos") == 2
    assert result.exit_code == 0, result.output
