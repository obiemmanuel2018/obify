from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess
from typing import Any, Protocol

from obify.motion.contracts import MotionProviderCapabilities


class MotionDurationAdapterError(RuntimeError):
    """Raised when a motion clip cannot be fitted to the requested duration."""


@dataclass(frozen=True)
class MotionDurationFitResult:
    output_path: Path
    target_duration_sec: float
    source_duration_sec: float | None
    operation: str
    metadata: dict[str, Any]


class MotionDurationAdapter(Protocol):
    """Boundary for making provider video output match Obify clip timing."""

    def fit_to_duration(self, source_path: Path, output_path: Path, *, target_duration_sec: float) -> MotionDurationFitResult:
        ...

    def concat_segments(
        self,
        segment_paths: tuple[Path, ...],
        output_path: Path,
        *,
        target_duration_sec: float,
    ) -> MotionDurationFitResult:
        ...


@dataclass(frozen=True)
class FFmpegMotionDurationAdapter:
    """Fit motion video outputs to exact clip durations using FFmpeg."""

    ffmpeg_exe: str = "ffmpeg"
    ffprobe_exe: str = "ffprobe"
    tolerance_sec: float = 0.08

    def fit_to_duration(self, source_path: Path, output_path: Path, *, target_duration_sec: float) -> MotionDurationFitResult:
        target = _positive_duration(target_duration_sec)
        source_duration = probe_duration(source_path, ffprobe_exe=self.ffprobe_exe)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        working_output = _working_output(source_path, output_path)
        if source_duration is not None and abs(source_duration - target) <= self.tolerance_sec:
            if source_path.resolve() == output_path.resolve():
                return MotionDurationFitResult(
                    output_path=output_path,
                    target_duration_sec=target,
                    source_duration_sec=source_duration,
                    operation="already_within_tolerance",
                    metadata={"fitted_duration_sec": source_duration, "tolerance_sec": self.tolerance_sec},
                )
            command = _copy_command(self.ffmpeg_exe, source_path, working_output)
            operation = "copy_within_tolerance"
        elif source_duration is not None and source_duration < target:
            command = _pad_command(self.ffmpeg_exe, source_path, working_output, target_duration_sec=target)
            operation = "pad_to_fit"
        else:
            command = _trim_command(self.ffmpeg_exe, source_path, working_output, target_duration_sec=target)
            operation = "trim_to_fit"
        _run(command, "ffmpeg motion duration fit failed")
        if working_output != output_path:
            working_output.replace(output_path)
        fitted_duration = probe_duration(output_path, ffprobe_exe=self.ffprobe_exe)
        if fitted_duration is not None and abs(fitted_duration - target) > max(self.tolerance_sec, 0.12):
            raise MotionDurationAdapterError(
                f"motion output duration mismatch after {operation}: {fitted_duration:.3f}s != {target:.3f}s"
            )
        return MotionDurationFitResult(
            output_path=output_path,
            target_duration_sec=target,
            source_duration_sec=source_duration,
            operation=operation,
            metadata={"fitted_duration_sec": fitted_duration, "tolerance_sec": self.tolerance_sec},
        )

    def concat_segments(
        self,
        segment_paths: tuple[Path, ...],
        output_path: Path,
        *,
        target_duration_sec: float,
    ) -> MotionDurationFitResult:
        if not segment_paths:
            raise MotionDurationAdapterError("cannot concatenate an empty motion segment list")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        list_path = output_path.with_suffix(output_path.suffix + ".concat.txt")
        list_path.write_text(
            "".join(f"file '{path.as_posix()}'\n" for path in segment_paths),
            encoding="utf-8",
        )
        raw_output = output_path.with_suffix(output_path.suffix + ".concat.raw.mp4")
        _run(
            [
                self.ffmpeg_exe,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(list_path),
                "-c",
                "copy",
                str(raw_output),
            ],
            "ffmpeg motion segment concat failed",
        )
        return self.fit_to_duration(raw_output, output_path, target_duration_sec=target_duration_sec)


def split_target_duration(target_duration_sec: float, capabilities: MotionProviderCapabilities) -> tuple[float, ...]:
    """Split a clip duration into provider-sized segment durations."""

    target = _positive_duration(target_duration_sec)
    max_sec = max(0.1, float(capabilities.duration.max_sec))
    if target <= max_sec or not capabilities.duration.split_longer_clips:
        return (round(target, 3),)
    segments: list[float] = []
    remaining = target
    while remaining > max_sec:
        segments.append(round(max_sec, 3))
        remaining = round(remaining - max_sec, 3)
    if remaining > 0:
        segments.append(round(remaining, 3))
    return tuple(segments)


def probe_duration(path: Path, *, ffprobe_exe: str = "ffprobe") -> float | None:
    command = [ffprobe_exe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)]
    try:
        result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=30)
        return round(float(result.stdout.strip()), 3)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _positive_duration(value: float) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise MotionDurationAdapterError("motion target duration must be a number") from exc
    if result <= 0:
        raise MotionDurationAdapterError("motion target duration must be greater than zero")
    return round(result, 3)


def _working_output(source_path: Path, output_path: Path) -> Path:
    if source_path.resolve() == output_path.resolve():
        return output_path.with_suffix(output_path.suffix + ".fit.tmp.mp4")
    return output_path


def _copy_command(ffmpeg_exe: str, source_path: Path, output_path: Path) -> list[str]:
    return [ffmpeg_exe, "-hide_banner", "-loglevel", "error", "-y", "-i", str(source_path), "-c", "copy", str(output_path)]


def _trim_command(ffmpeg_exe: str, source_path: Path, output_path: Path, *, target_duration_sec: float) -> list[str]:
    return [
        ffmpeg_exe,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source_path),
        "-t",
        f"{target_duration_sec:.3f}",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(output_path),
    ]


def _pad_command(ffmpeg_exe: str, source_path: Path, output_path: Path, *, target_duration_sec: float) -> list[str]:
    return [
        ffmpeg_exe,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source_path),
        "-vf",
        f"tpad=stop_mode=clone:stop_duration={target_duration_sec:.3f}",
        "-t",
        f"{target_duration_sec:.3f}",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(output_path),
    ]


def _run(command: list[str], message: str) -> None:
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as exc:
        raise MotionDurationAdapterError(f"{message}: {exc}") from exc
    if result.returncode != 0:
        raise MotionDurationAdapterError(result.stderr.strip() or message)
