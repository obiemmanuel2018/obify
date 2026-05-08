import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from obify.core.duration import probe_duration_sec, FFprobeError


def _ffprobe_json(duration: float) -> str:
    return json.dumps({"format": {"duration": str(duration)}})


def test_probe_duration_returns_seconds(tmp_path: Path):
    fake_path = tmp_path / "x.mp3"
    fake_path.write_bytes(b"x")
    with patch("subprocess.run") as run:
        run.return_value = subprocess.CompletedProcess(
            args=[], returncode=0, stdout=_ffprobe_json(4.823), stderr=""
        )
        d = probe_duration_sec(fake_path)
    assert d == pytest.approx(4.823)


def test_probe_duration_missing_file(tmp_path: Path):
    with pytest.raises(FFprobeError) as ei:
        probe_duration_sec(tmp_path / "does-not-exist.mp3")
    assert "not found" in str(ei.value).lower()


def test_probe_duration_ffprobe_failure(tmp_path: Path):
    fake_path = tmp_path / "x.mp3"
    fake_path.write_bytes(b"x")
    with patch("subprocess.run") as run:
        run.return_value = subprocess.CompletedProcess(
            args=[], returncode=1, stdout="", stderr="bad input"
        )
        with pytest.raises(FFprobeError) as ei:
            probe_duration_sec(fake_path)
    assert "bad input" in str(ei.value)


def test_probe_duration_ffprobe_not_installed(tmp_path: Path):
    fake_path = tmp_path / "x.mp3"
    fake_path.write_bytes(b"x")
    with patch("subprocess.run", side_effect=FileNotFoundError):
        with pytest.raises(FFprobeError) as ei:
            probe_duration_sec(fake_path)
    assert "ffprobe" in str(ei.value).lower()
