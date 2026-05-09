import shutil
import subprocess
from pathlib import Path

import pytest

from click.testing import CliRunner

from obify.cli.main import cli


FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "multi-feature-video"


@pytest.fixture
def multi_video(tmp_path: Path) -> Path:
    if not FIXTURE.exists():
        pytest.skip("fixture missing; run python tests/fixtures/generate_fixtures.py")
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not on PATH")
    dest = tmp_path / "multi-feature-video"
    shutil.copytree(FIXTURE, dest, ignore=shutil.ignore_patterns(".state.json", "output"))
    return dest


def test_ffmpeg_renders_multi_feature_video(multi_video: Path):
    runner = CliRunner()
    result = runner.invoke(cli, ["build", "--renderer", "ffmpeg", str(multi_video)])
    assert result.exit_code == 0, result.output
    out = multi_video / "output" / "multi-feature-test.mp4"
    assert out.exists()
    assert out.stat().st_size > 1024
    duration = subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=nw=1:nk=1", str(out),
    ], text=True).strip()
    assert 7.7 < float(duration) < 8.3  # ~8s total (3s + 5s) ±0.3s
