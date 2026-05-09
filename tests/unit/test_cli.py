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


def _write_minimal_manifest(video_dir: Path) -> None:
    """Write a 1-scene manifest with stub assets."""
    assets = video_dir / "assets"
    (assets / "voiceover").mkdir(parents=True)
    (assets / "stills").mkdir(parents=True)
    (assets / "voiceover" / "scene-01.mp3").write_bytes(b"\x00" * 32)
    (assets / "stills" / "scene-01.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (video_dir / "manifest.yaml").write_text(
        "version: 1\n"
        "title: Test\n"
        "slug: test\n"
        "output:\n"
        "  resolution: 1920x1080\n"
        "  framerate: 30\n"
        "  format: mp4\n"
        "  codec: h264\n"
        "scenes:\n"
        "  - id: scene-01\n"
        "    voiceover: assets/voiceover/scene-01.mp3\n"
        "    visual:\n"
        "      type: still\n"
        "      path: assets/stills/scene-01.png\n",
        encoding="utf-8",
    )


def test_content_root_resolves_video_by_bare_name(tmp_path: Path):
    """obify validate <video-folder-name> finds the video via content_root glob."""
    content = tmp_path / "content"
    video_dir = content / "channels" / "horror" / "videos" / "2026-05-08-test"
    video_dir.mkdir(parents=True)
    _write_minimal_manifest(video_dir)

    s = tmp_path / "obify.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    with patch("obify.core.assembler.probe_duration_sec", return_value=2.0):
        result = runner.invoke(cli, ["--settings", str(s), "validate", "2026-05-08-test"])
    assert result.exit_code == 0, result.output


def test_content_root_glob_errors_on_ambiguous_video(tmp_path: Path):
    """A video name that exists in two channels yields a clear UsageError."""
    content = tmp_path / "content"
    for ch in ("horror", "comedy"):
        d = content / "channels" / ch / "videos" / "2026-05-08-test"
        d.mkdir(parents=True)
        _write_minimal_manifest(d)

    s = tmp_path / "obify.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(s), "validate", "2026-05-08-test"])
    assert result.exit_code != 0
    # UsageError exit code from Click is 2; output mentions the channels
    assert "ambiguous" in result.output.lower()
    assert "horror" in result.output and "comedy" in result.output


def test_content_root_glob_falls_through_when_zero_matches(tmp_path: Path):
    """A name that doesn't match anything resolves to the bare path so the
    existence check below produces the standard 'no manifest' error path."""
    content = tmp_path / "content"
    (content / "channels").mkdir(parents=True)

    s = tmp_path / "obify.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(s), "validate", "nonexistent"])
    assert result.exit_code != 0
    # NOT an "ambiguous" error — should be the normal "no manifest.yaml" failure
    assert "ambiguous" not in result.output.lower()


def test_resolve_channel_path_finds_channel_under_content_root(tmp_path: Path):
    """obify batch <channel-name> finds the channel via content_root."""
    content = tmp_path / "content"
    channel_dir = content / "channels" / "horror"
    channel_dir.mkdir(parents=True)
    (channel_dir / "videos").mkdir()  # empty videos dir is fine; batch handles "no videos found"

    s = tmp_path / "obify.yaml"
    s.write_text(f"content_root: {content.as_posix()}\n", encoding="utf-8")

    runner = CliRunner()
    result = runner.invoke(cli, ["--settings", str(s), "batch", "horror"])
    assert result.exit_code == 0  # "no videos found" is a clean exit
    assert "no videos found" in result.output.lower() or "0 rendered" in result.output.lower()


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


def test_transcribe_command_runs_on_voiceover_files(tmp_path):
    # Set up a video dir with assets/voiceover/ containing two fake MP3s
    video_dir = tmp_path / "ep01"
    vo_dir = video_dir / "assets" / "voiceover"
    vo_dir.mkdir(parents=True)
    (vo_dir / "01.mp3").write_bytes(b"fake1")
    (vo_dir / "02.mp3").write_bytes(b"fake2")

    # Mock transcribe_audio to return a fake Transcription
    from obify.core.transcription import Transcription, Word
    fake = Transcription(words=[Word(start=0.0, end=0.5, text="hi")])
    with patch("obify.core.transcription.transcribe", return_value=fake) as mock_t:
        runner = CliRunner()
        result = runner.invoke(cli, ["transcribe", str(video_dir)])
        assert result.exit_code == 0, result.output
        # Both MP3s should have been processed
        assert mock_t.call_count == 2
        assert "01.mp3" in result.output and "02.mp3" in result.output


def test_transcribe_command_errors_when_no_voiceover_dir(tmp_path):
    video_dir = tmp_path / "ep01"
    video_dir.mkdir()
    runner = CliRunner()
    result = runner.invoke(cli, ["transcribe", str(video_dir)])
    assert result.exit_code != 0
    assert "no assets/voiceover" in result.output


def test_transcribe_command_warns_on_empty_voiceover_dir(tmp_path):
    video_dir = tmp_path / "ep01"
    (video_dir / "assets" / "voiceover").mkdir(parents=True)
    runner = CliRunner()
    result = runner.invoke(cli, ["transcribe", str(video_dir)])
    assert result.exit_code == 0
    assert "no voiceover" in result.output.lower()
