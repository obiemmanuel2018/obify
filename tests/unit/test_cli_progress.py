import io
import sys
from pathlib import Path

import pytest
from rich.console import Console

from obify.cli.progress import BuildProgress, BatchProgress


def _capture_console() -> Console:
    """Return a Console that writes to an in-memory file (force_terminal=False)."""
    return Console(file=io.StringIO(), force_terminal=False, force_interactive=False)


def test_build_progress_non_tty_logs_milestones():
    console = _capture_console()
    with BuildProgress(video_name="my-video", console=console) as p:
        for f in (0.1, 0.26, 0.51, 0.76, 1.0):
            p.update(f)
    out = console.file.getvalue()
    assert "my-video" in out
    assert "25%" in out
    assert "50%" in out
    assert "75%" in out
    assert "100%" in out


def test_build_progress_clamps_fraction():
    console = _capture_console()
    with BuildProgress(video_name="v", console=console) as p:
        p.update(-0.5)   # below zero → clamped to 0
        p.update(2.0)    # above one  → clamped to 1
    # No exception, no garbage in output
    out = console.file.getvalue()
    assert "v" in out


def test_batch_progress_tracks_status_counts():
    console = _capture_console()
    with BatchProgress(total_videos=3, console=console) as bp:
        with bp.start_video("a"):
            pass
        bp.video_done(status="rendered")
        with bp.start_video("b"):
            pass
        bp.video_done(status="skipped")
        with bp.start_video("c"):
            pass
        bp.video_done(status="failed")
    out = console.file.getvalue()
    assert "1 rendered" in out
    assert "1 skipped" in out
    assert "1 failed" in out


def test_batch_progress_unknown_status_raises():
    console = _capture_console()
    with BatchProgress(total_videos=1, console=console) as bp:
        with pytest.raises(ValueError, match="unknown status"):
            bp.video_done(status="bogus")


def test_batch_progress_start_video_yields_progress():
    console = _capture_console()
    with BatchProgress(total_videos=1, console=console) as bp:
        with bp.start_video("only-one") as rp:
            rp.update(0.5)
            rp.update(1.0)
        bp.video_done(status="rendered")
    out = console.file.getvalue()
    assert "only-one" in out
    assert "rendered" in out
