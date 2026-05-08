from pathlib import Path
import shutil
import subprocess

import pytest

from obify.cli.main import cli
from click.testing import CliRunner


pytestmark = pytest.mark.integration


FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "tiny-video"


@pytest.fixture
def tiny_video(tmp_path: Path) -> Path:
    if not FIXTURE.exists():
        pytest.skip("fixture missing; run python tests/fixtures/generate_fixtures.py")
    dest = tmp_path / "tiny-video"
    shutil.copytree(FIXTURE, dest, ignore=shutil.ignore_patterns(".state.json", "output"))
    return dest


def test_resolve_renders_tiny_video(tiny_video: Path):
    runner = CliRunner()
    result = runner.invoke(cli, ["build", "--renderer", "resolve", str(tiny_video)])
    assert result.exit_code == 0, result.output
    out = tiny_video / "output" / "tiny-test.mp4"
    assert out.exists()
    assert out.stat().st_size > 1024
    duration = subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=nw=1:nk=1", str(out),
    ], text=True).strip()
    # ~5 seconds total (2 + 3) within ±0.3s tolerance
    assert 4.5 < float(duration) < 5.5
