from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from obify.core.models import SceneList


@dataclass(frozen=True)
class QualityCheck:
    name: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class QualityReport:
    output_path: Path
    checks: list[QualityCheck]

    @property
    def ok(self) -> bool:
        return all(check.ok for check in self.checks)

    def summary(self) -> str:
        passed = sum(1 for check in self.checks if check.ok)
        return f"{passed}/{len(self.checks)} checks passed"

    def failures(self) -> list[QualityCheck]:
        return [check for check in self.checks if not check.ok]


class QualityProbeError(RuntimeError):
    pass


_FFPROBE_TIMEOUT_SEC = 30
_FFMPEG_ANALYSIS_TIMEOUT_SEC = 600

_BLACK_RE = re.compile(
    r"black_start:(?P<start>[0-9.]+)\s+black_end:(?P<end>[0-9.]+)\s+black_duration:(?P<duration>[0-9.]+)"
)
_MAX_VOLUME_RE = re.compile(r"max_volume:\s+(?P<value>-?(?:inf|\d+(?:\.\d+)?))\s+dB")
_MEAN_VOLUME_RE = re.compile(r"mean_volume:\s+(?P<value>-?(?:inf|\d+(?:\.\d+)?))\s+dB")


def _probe(path: Path) -> dict:
    cmd = [
        "ffprobe",
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=_FFPROBE_TIMEOUT_SEC)
    except FileNotFoundError as exc:
        raise QualityProbeError("ffprobe binary not found on PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise QualityProbeError(
            f"ffprobe timed out after {_FFPROBE_TIMEOUT_SEC}s"
        ) from exc
    if proc.returncode != 0:
        raise QualityProbeError(proc.stderr.strip() or "ffprobe failed")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise QualityProbeError("ffprobe returned invalid JSON") from exc


def _fps(stream: dict) -> float | None:
    raw = stream.get("avg_frame_rate") or stream.get("r_frame_rate")
    if not raw or raw == "0/0":
        return None
    num, _, den = raw.partition("/")
    try:
        numerator = float(num)
        denominator = float(den) if den else 1.0
    except ValueError:
        return None
    if denominator == 0:
        return None
    return numerator / denominator


def _playback_analysis(path: Path) -> str:
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        "-i",
        str(path),
        "-vf",
        "blackdetect=d=0.5:pix_th=0.10",
        "-af",
        "volumedetect",
        "-f",
        "null",
        "-",
    ]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=_FFMPEG_ANALYSIS_TIMEOUT_SEC
        )
    except FileNotFoundError as exc:
        raise QualityProbeError("ffmpeg binary not found on PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise QualityProbeError(
            f"ffmpeg analysis timed out after {_FFMPEG_ANALYSIS_TIMEOUT_SEC}s"
        ) from exc
    if proc.returncode != 0:
        raise QualityProbeError(proc.stderr.strip() or "ffmpeg analysis failed")
    return proc.stderr


def _black_segments(stderr: str) -> list[tuple[float, float, float]]:
    segments: list[tuple[float, float, float]] = []
    for match in _BLACK_RE.finditer(stderr):
        segments.append((
            float(match.group("start")),
            float(match.group("end")),
            float(match.group("duration")),
        ))
    return segments


def _volume_value(pattern: re.Pattern[str], stderr: str) -> float | None:
    match = pattern.search(stderr)
    if match is None:
        return None
    value = match.group("value")
    if value == "-inf":
        return float("-inf")
    if value == "inf":
        return float("inf")
    return float(value)


def _fmt_db(value: float | None) -> str:
    if value is None:
        return "unknown"
    if value == float("-inf"):
        return "-inf dB"
    if value == float("inf"):
        return "inf dB"
    return f"{value:.1f} dB"


def inspect_output(output_path: Path, scene_list: SceneList) -> QualityReport:
    checks: list[QualityCheck] = []
    output_path = Path(output_path)
    if not output_path.exists():
        return QualityReport(output_path, [
            QualityCheck("output_exists", False, f"missing: {output_path}")
        ])

    data = _probe(output_path)
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = data.get("format", {})

    checks.append(QualityCheck(
        "output_exists",
        True,
        f"{output_path.stat().st_size} bytes",
    ))
    checks.append(QualityCheck(
        "video_stream",
        video is not None,
        video.get("codec_name", "present") if video else "missing",
    ))
    checks.append(QualityCheck(
        "audio_stream",
        audio is not None,
        audio.get("codec_name", "present") if audio else "missing",
    ))

    expected = scene_list.output
    if video:
        actual_w = int(video.get("width", 0))
        actual_h = int(video.get("height", 0))
        checks.append(QualityCheck(
            "resolution",
            actual_w == expected.width and actual_h == expected.height,
            f"{actual_w}x{actual_h}, expected {expected.width}x{expected.height}",
        ))
        actual_fps = _fps(video)
        checks.append(QualityCheck(
            "framerate",
            actual_fps is not None and abs(actual_fps - expected.framerate) < 0.05,
            f"{actual_fps:.3f} fps, expected {expected.framerate}" if actual_fps else "unknown",
        ))
        checks.append(QualityCheck(
            "pixel_format",
            video.get("pix_fmt") == "yuv420p",
            f"{video.get('pix_fmt')}, expected yuv420p",
        ))

    try:
        actual_duration = float(fmt.get("duration"))
    except (TypeError, ValueError):
        actual_duration = None
    expected_duration = scene_list.total_duration_sec
    checks.append(QualityCheck(
        "duration",
        actual_duration is not None and abs(actual_duration - expected_duration) <= 0.5,
        (
            f"{actual_duration:.3f}s, expected {expected_duration:.3f}s"
            if actual_duration is not None
            else f"unknown, expected {expected_duration:.3f}s"
        ),
    ))

    if audio:
        checks.append(QualityCheck(
            "audio_codec",
            audio.get("codec_name") == "aac",
            f"{audio.get('codec_name')}, expected aac",
        ))

    if video and audio:
        analysis = _playback_analysis(output_path)
        black_segments = _black_segments(analysis)
        if black_segments:
            detail = ", ".join(
                f"{start:.2f}-{end:.2f}s ({duration:.2f}s)"
                for start, end, duration in black_segments[:3]
            )
            if len(black_segments) > 3:
                detail += f", +{len(black_segments) - 3} more"
        else:
            detail = "none >= 0.5s"
        checks.append(QualityCheck(
            "black_frames",
            True,
            detail,
        ))

        max_volume = _volume_value(_MAX_VOLUME_RE, analysis)
        mean_volume = _volume_value(_MEAN_VOLUME_RE, analysis)
        checks.append(QualityCheck(
            "audio_peak",
            max_volume is not None and max_volume <= -0.1,
            f"max {_fmt_db(max_volume)}, mean {_fmt_db(mean_volume)}; clipping threshold -0.1 dB",
        ))

    return QualityReport(output_path, checks)
