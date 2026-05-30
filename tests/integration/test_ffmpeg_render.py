import shutil
import struct
import subprocess
import zlib
from pathlib import Path

import pytest

from click.testing import CliRunner

from obify.cli.main import cli


FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "tiny-video"


@pytest.fixture
def tiny_video(tmp_path: Path) -> Path:
    if not FIXTURE.exists():
        pytest.skip("fixture missing; run python tests/fixtures/generate_fixtures.py")
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not on PATH")
    dest = tmp_path / "tiny-video"
    shutil.copytree(FIXTURE, dest, ignore=shutil.ignore_patterns(".state.json", "output"))
    return dest


def test_ffmpeg_renders_tiny_video(tiny_video: Path):
    runner = CliRunner()
    result = runner.invoke(cli, ["build", "--renderer", "ffmpeg", str(tiny_video)])
    assert result.exit_code == 0, result.output
    out = tiny_video / "output" / "tiny-test.mp4"
    assert out.exists()
    assert out.stat().st_size > 1024
    duration = subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=nw=1:nk=1", str(out),
    ], text=True).strip()
    assert 4.7 < float(duration) < 5.3  # ~5s ± 0.3 tolerance


# ---------------------------------------------------------------------------
# Helpers for within-scene xfade integration test (self-contained, no fixture)
# ---------------------------------------------------------------------------

def _make_png(path: Path, w: int, h: int, rgb: tuple) -> None:
    """Inline 1-color PNG generator. Same approach as generate_fixtures._png_solid."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    raw = b""
    for _ in range(h):
        raw += b"\x00" + bytes(rgb) * w
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    idat = zlib.compress(raw, 9)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", idat)
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png)


def _make_silent_mp3(path: Path, duration_sec: float) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
            "-t", str(duration_sec),
            "-q:a", "9",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


# ---------------------------------------------------------------------------
# The test
# ---------------------------------------------------------------------------

def test_within_scene_xfade_end_to_end(tmp_path: Path):
    """Render a 3-still scene with transition_dur_sec=0.5 via build_command + real
    ffmpeg. ffprobe-measured duration must equal the manifest's logical scene
    duration (7.5 s) within 0.1 s — verifies the centered-on-boundary timing
    model preserves total length.
    """
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not on PATH")
    if shutil.which("ffprobe") is None:
        pytest.skip("ffprobe not on PATH")

    from obify.core.models import (
        AudioSettings,
        OutputSettings,
        Scene,
        SceneList,
        StillVisual,
        VisualClip,
    )
    from obify.renderers.ffmpeg.filtergraph import build_command

    # Three distinct solid-colour PNGs and a silent VO of matching length.
    a = tmp_path / "a.png"
    _make_png(a, 320, 180, (200, 0, 0))
    b = tmp_path / "b.png"
    _make_png(b, 320, 180, (0, 200, 0))
    c = tmp_path / "c.png"
    _make_png(c, 320, 180, (0, 0, 200))
    vo = tmp_path / "vo.mp3"
    _make_silent_mp3(vo, 7.5)

    visuals = [
        VisualClip(visual=StillVisual(path=a, ken_burns=None), duration_sec=2.0),
        VisualClip(visual=StillVisual(path=b, ken_burns=None), duration_sec=3.0),
        VisualClip(visual=StillVisual(path=c, ken_burns=None), duration_sec=2.5),
    ]
    scene = Scene(
        id="s0",
        start_sec=0.0,
        duration_sec=7.5,
        voiceover_path=vo,
        visuals=visuals,
        transition_in=None,
    )
    sl = SceneList(
        title="T",
        slug="t",
        output=OutputSettings(
            width=320,
            height=180,
            framerate=24,
            codec="h264",
            transition_dur_sec=0.5,
        ),
        scenes=[scene],
        audio=AudioSettings(music=[], voiceover_gain_db=0.0),
        intro=None,
        outro=None,
    )

    out = tmp_path / "v.mp4"
    cmd = build_command(sl, out)
    subprocess.run(cmd, check=True, capture_output=True)

    assert out.exists() and out.stat().st_size > 0

    probe = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=nw=1:nk=1",
            str(out),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    duration = float(probe.stdout.strip())
    # Expected total: 7.5 s (sum of logical durations); allow 0.1 s slop.
    assert abs(duration - 7.5) < 0.1, f"expected ~7.5s, got {duration}"


def test_inter_scene_xfade_preserves_logical_duration(tmp_path: Path):
    """Scene-to-scene dissolves must not shorten the master video timeline.

    The voiceover timeline is the sum of scene durations, so a 0.5s dissolve
    between two scenes should still render a 5.0s video, not 4.5s.
    """
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not on PATH")
    if shutil.which("ffprobe") is None:
        pytest.skip("ffprobe not on PATH")

    from obify.core.models import (
        AudioSettings,
        OutputSettings,
        Scene,
        SceneList,
        StillVisual,
        VisualClip,
    )
    from obify.renderers.ffmpeg.filtergraph import build_command

    a = tmp_path / "scene_a.png"
    _make_png(a, 320, 180, (220, 40, 40))
    b = tmp_path / "scene_b.png"
    _make_png(b, 320, 180, (40, 40, 220))
    vo_a = tmp_path / "vo_a.mp3"
    vo_b = tmp_path / "vo_b.mp3"
    _make_silent_mp3(vo_a, 2.0)
    _make_silent_mp3(vo_b, 3.0)

    scenes = [
        Scene(
            id="s1",
            start_sec=0.0,
            duration_sec=2.0,
            voiceover_path=vo_a,
            visuals=[VisualClip(visual=StillVisual(path=a, ken_burns=None), duration_sec=2.0)],
            transition_in=None,
        ),
        Scene(
            id="s2",
            start_sec=2.0,
            duration_sec=3.0,
            voiceover_path=vo_b,
            visuals=[VisualClip(visual=StillVisual(path=b, ken_burns=None), duration_sec=3.0)],
            transition_in="dissolve",
        ),
    ]
    sl = SceneList(
        title="T",
        slug="t",
        output=OutputSettings(
            width=320,
            height=180,
            framerate=24,
            codec="h264",
            transition_dur_sec=0.5,
        ),
        scenes=scenes,
        audio=AudioSettings(music=[], voiceover_gain_db=0.0),
        intro=None,
        outro=None,
    )

    out = tmp_path / "inter_scene.mp4"
    subprocess.run(build_command(sl, out), check=True, capture_output=True)

    probe = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "stream=duration",
            "-select_streams", "v:0",
            "-of", "default=nw=1:nk=1",
            str(out),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    duration = float(probe.stdout.strip())
    assert abs(duration - 5.0) < 0.1, f"expected ~5.0s, got {duration}"
