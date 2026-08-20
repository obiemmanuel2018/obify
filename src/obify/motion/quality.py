from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class MotionOutputInspection:
    """Technical inspection for one rendered motion output."""

    status: str
    path: Path
    duration_sec: float | None = None
    width: int | None = None
    height: int | None = None
    has_video: bool = False
    black_frame_ratio: float | None = None
    issues: tuple[str, ...] = ()
    metadata: dict[str, Any] | None = None

    @property
    def passed(self) -> bool:
        return self.status == "passed"


@dataclass(frozen=True)
class MotionQualityPolicy:
    """Thresholds for deterministic motion output checks."""

    duration_tolerance_sec: float = 0.25
    min_width: int = 320
    min_height: int = 180
    max_black_frame_ratio: float = 0.92
    min_motion_mean_abs_diff: float = 0.08
    min_motion_changed_pixel_ratio: float = 0.05
    max_motion_mean_abs_diff: float = 38.0
    max_adjacent_mean_abs_diff: float = 16.0


def inspect_motion_output(
    path: Path,
    *,
    expected_duration_sec: float,
    provider_report_path: Path | None = None,
    policy: MotionQualityPolicy | None = None,
    ffmpeg_exe: str = "ffmpeg",
    ffprobe_exe: str = "ffprobe",
) -> MotionOutputInspection:
    """Inspect one rendered motion clip before final assembly consumes it."""

    policy = policy or MotionQualityPolicy()
    issues: list[str] = []
    metadata: dict[str, Any] = {}
    if not path.exists() or path.stat().st_size <= 0:
        return MotionOutputInspection(status="failed", path=path, issues=("missing_output",))
    if provider_report_path is not None and not provider_report_path.exists():
        issues.append("missing_provider_report")
    provider_report = _read_provider_report(provider_report_path) if provider_report_path is not None else None
    if provider_report_path is not None and provider_report_path.exists():
        if provider_report is None:
            issues.append("invalid_provider_report")
        else:
            metadata["provider_report"] = _provider_report_summary(provider_report)
            issues.extend(_provider_report_issues(provider_report, expected_duration_sec=expected_duration_sec))
    media = _probe_media(path, ffprobe_exe=ffprobe_exe)
    if media is None:
        return MotionOutputInspection(status="failed", path=path, issues=(*issues, "ffprobe_failed"))
    duration = _duration(media)
    width, height = _resolution(media)
    has_video = width is not None and height is not None
    if not has_video:
        issues.append("missing_video_stream")
    if duration is None or duration <= 0:
        issues.append("missing_duration")
    elif abs(duration - expected_duration_sec) > policy.duration_tolerance_sec:
        issues.append("duration_mismatch")
    if width is not None and width < policy.min_width:
        issues.append("width_too_small")
    if height is not None and height < policy.min_height:
        issues.append("height_too_small")
    black_ratio = _black_frame_ratio(
        path,
        duration_sec=duration,
        ffmpeg_exe=ffmpeg_exe,
    )
    if black_ratio is not None:
        metadata["black_frame_ratio"] = black_ratio
        if black_ratio >= policy.max_black_frame_ratio:
            issues.append("mostly_black_video")
    motion_change = _motion_change_metrics(
        path,
        duration_sec=duration,
        ffmpeg_exe=ffmpeg_exe,
    )
    if motion_change is not None:
        metadata["motion_change"] = motion_change
        if (
            motion_change["mean_abs_diff"] < policy.min_motion_mean_abs_diff
            or motion_change["changed_pixel_ratio"] < policy.min_motion_changed_pixel_ratio
        ):
            issues.append("low_motion_change")
        if motion_change["mean_abs_diff"] > policy.max_motion_mean_abs_diff:
            issues.append("excessive_motion_change")
    adjacent_change = _adjacent_frame_change_metrics(
        path,
        duration_sec=duration,
        ffmpeg_exe=ffmpeg_exe,
    )
    if adjacent_change is not None:
        metadata["adjacent_frame_change"] = adjacent_change
        if adjacent_change["max_mean_abs_diff"] > policy.max_adjacent_mean_abs_diff:
            issues.append("motion_jump")
    return MotionOutputInspection(
        status="failed" if issues else "passed",
        path=path,
        duration_sec=duration,
        width=width,
        height=height,
        has_video=has_video,
        black_frame_ratio=black_ratio,
        issues=tuple(dict.fromkeys(issues)),
        metadata=metadata,
    )


def _probe_media(path: Path, *, ffprobe_exe: str) -> dict[str, Any] | None:
    result = subprocess.run(
        [
            ffprobe_exe,
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,width,height:format=duration",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        return None
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def _duration(media: dict[str, Any]) -> float | None:
    format_data = media.get("format")
    if not isinstance(format_data, dict):
        return None
    try:
        return round(float(format_data.get("duration")), 3)
    except (TypeError, ValueError):
        return None


def _resolution(media: dict[str, Any]) -> tuple[int | None, int | None]:
    streams = media.get("streams")
    if not isinstance(streams, list):
        return None, None
    for stream in streams:
        if not isinstance(stream, dict) or stream.get("codec_type") != "video":
            continue
        try:
            return int(stream.get("width")), int(stream.get("height"))
        except (TypeError, ValueError):
            return None, None
    return None, None


def _black_frame_ratio(path: Path, *, duration_sec: float | None, ffmpeg_exe: str) -> float | None:
    if duration_sec is None or duration_sec <= 0:
        return None
    try:
        result = subprocess.run(
            [
                ffmpeg_exe,
                "-hide_banner",
                "-nostats",
                "-i",
                str(path),
                "-vf",
                "blackdetect=d=0.1:pic_th=0.98",
                "-an",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    black_durations: list[float] = []
    for line in result.stderr.splitlines():
        marker = "black_duration:"
        if marker not in line:
            continue
        try:
            black_durations.append(float(line.rsplit(marker, 1)[1].split()[0]))
        except (IndexError, ValueError):
            continue
    if not black_durations:
        return 0.0
    return round(min(1.0, sum(black_durations) / duration_sec), 4)


def _motion_change_metrics(path: Path, *, duration_sec: float | None, ffmpeg_exe: str) -> dict[str, float] | None:
    if duration_sec is None or duration_sec <= 0.2:
        return None
    sample_times = (0.0, max(0.0, duration_sec * 0.5), max(0.0, duration_sec - 0.08))
    frames = tuple(
        _read_sample_frame(path, timestamp_sec=timestamp, ffmpeg_exe=ffmpeg_exe)
        for timestamp in sample_times
    )
    if any(frame is None for frame in frames):
        return None
    first, middle, last = frames  # type: ignore[misc]
    first_last = _frame_difference(first, last)
    first_middle = _frame_difference(first, middle)
    middle_last = _frame_difference(middle, last)
    return {
        "mean_abs_diff": round(
            max(
                first_last["mean_abs_diff"],
                first_middle["mean_abs_diff"],
                middle_last["mean_abs_diff"],
            ),
            4,
        ),
        "changed_pixel_ratio": round(
            max(
                first_last["changed_pixel_ratio"],
                first_middle["changed_pixel_ratio"],
                middle_last["changed_pixel_ratio"],
            ),
            4,
        ),
    }


def _adjacent_frame_change_metrics(
    path: Path,
    *,
    duration_sec: float | None,
    ffmpeg_exe: str,
) -> dict[str, float] | None:
    if duration_sec is None or duration_sec <= 0.2:
        return None
    last_timestamp = max(0.0, duration_sec - 0.08)
    sample_times = tuple(last_timestamp * index / 6 for index in range(7))
    frames = tuple(
        _read_sample_frame(path, timestamp_sec=timestamp, ffmpeg_exe=ffmpeg_exe)
        for timestamp in sample_times
    )
    if any(frame is None for frame in frames):
        return None
    differences = tuple(
        _frame_difference(left, right)["mean_abs_diff"]
        for left, right in zip(frames, frames[1:])
    )
    if not differences:
        return None
    return {
        "max_mean_abs_diff": round(max(differences), 4),
        "mean_abs_diff": round(sum(differences) / len(differences), 4),
    }


def _read_sample_frame(path: Path, *, timestamp_sec: float, ffmpeg_exe: str) -> bytes | None:
    try:
        result = subprocess.run(
            [
                ffmpeg_exe,
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                f"{timestamp_sec:.3f}",
                "-i",
                str(path),
                "-frames:v",
                "1",
                "-vf",
                "scale=160:90,format=rgb24",
                "-f",
                "rawvideo",
                "-",
            ],
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    expected_size = 160 * 90 * 3
    if result.returncode != 0 or len(result.stdout) < expected_size:
        return None
    return result.stdout[:expected_size]


def _frame_difference(left: bytes, right: bytes) -> dict[str, float]:
    if len(left) != len(right) or not left:
        return {"mean_abs_diff": 0.0, "changed_pixel_ratio": 0.0}
    total = 0
    changed_pixels = 0
    pixel_count = len(left) // 3
    for index in range(len(left)):
        total += abs(left[index] - right[index])
    for index in range(0, len(left), 3):
        if left[index : index + 3] != right[index : index + 3]:
            changed_pixels += 1
    return {
        "mean_abs_diff": total / len(left),
        "changed_pixel_ratio": changed_pixels / pixel_count if pixel_count else 0.0,
    }


def _read_provider_report(path: Path | None) -> dict[str, Any] | None:
    if path is None or not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _provider_report_summary(report: dict[str, Any]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for key in (
        "provider",
        "request_id",
        "clip_id",
        "returncode",
        "elapsed_sec",
        "raw_output_path",
        "raw_output_kept",
        "output_path",
        "preset_library_version",
        "preset",
        "intensity",
        "direction",
    ):
        value = report.get(key)
        if isinstance(value, (str, int, float, bool)) or value is None:
            summary[key] = value
    duration_fit = report.get("duration_fit")
    if isinstance(duration_fit, dict):
        summary["duration_fit"] = {
            key: value
            for key, value in duration_fit.items()
            if isinstance(value, (str, int, float, bool)) or value is None
        }
    return summary


def _provider_report_issues(report: dict[str, Any], *, expected_duration_sec: float) -> list[str]:
    issues: list[str] = []
    provider = report.get("provider")
    returncode = report.get("returncode")
    if isinstance(returncode, int) and returncode != 0:
        issues.append("provider_command_failed")
    report_duration = _safe_float(report.get("duration_sec"))
    if report_duration is not None and abs(report_duration - expected_duration_sec) > 0.25:
        issues.append("provider_report_duration_mismatch")
    if provider == "depthflow":
        issues.extend(_depthflow_provider_report_issues(report))
    return issues


def _depthflow_provider_report_issues(report: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    if not isinstance(report.get("command"), list) or not report.get("command"):
        issues.append("missing_depthflow_command")
    duration_fit = report.get("duration_fit")
    if not isinstance(duration_fit, dict) or not duration_fit:
        issues.append("missing_depthflow_duration_fit")
    return issues


def _safe_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
