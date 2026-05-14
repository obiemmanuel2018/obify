import json
import subprocess
from pathlib import Path


_FFPROBE_TIMEOUT_SEC = 30


class FFprobeError(Exception):
    """Raised when ffprobe fails or is not installed."""


def probe_duration_sec(path: Path) -> float:
    """Return the audio/video duration of `path` in seconds via ffprobe."""
    if not path.exists():
        raise FFprobeError(f"file not found: {path}")

    cmd = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "json",
        str(path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=_FFPROBE_TIMEOUT_SEC)
    except FileNotFoundError as e:
        raise FFprobeError(
            "ffprobe binary not found on PATH. Install ffmpeg and retry."
        ) from e
    except subprocess.TimeoutExpired as e:
        raise FFprobeError(
            f"ffprobe timed out after {_FFPROBE_TIMEOUT_SEC}s for {path}"
        ) from e

    if proc.returncode != 0:
        raise FFprobeError(f"ffprobe failed for {path}: {proc.stderr.strip()}")

    try:
        data = json.loads(proc.stdout)
        return float(data["format"]["duration"])
    except (json.JSONDecodeError, KeyError, ValueError) as e:
        raise FFprobeError(f"could not parse ffprobe output for {path}: {e}") from e
