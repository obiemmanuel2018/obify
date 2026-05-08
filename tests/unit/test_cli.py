from pathlib import Path
import yaml
import pytest
from click.testing import CliRunner

from obify.cli.main import cli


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
    result = runner.invoke(cli, ["build", str(v), "--fake-renderer"])
    assert result.exit_code == 0, result.output
    assert (v / "output" / "v.mp4").exists()
    assert "rendered" in result.output.lower()


def test_build_command_skips_on_repeat(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    runner = CliRunner()
    runner.invoke(cli, ["build", str(v), "--fake-renderer"])
    result = runner.invoke(cli, ["build", str(v), "--fake-renderer"])
    assert "skipped" in result.output.lower()


def test_build_command_force_rerenders(tmp_path: Path, stub_duration):
    v = _make_video(tmp_path)
    runner = CliRunner()
    runner.invoke(cli, ["build", str(v), "--fake-renderer"])
    result = runner.invoke(cli, ["build", str(v), "--fake-renderer", "--force"])
    assert "rendered" in result.output.lower()
