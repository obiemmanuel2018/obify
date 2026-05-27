from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timezone
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from obify.core.models import SceneList

QualitySeverity = Literal["error", "warning"]


@dataclass(frozen=True)
class QualityCheck:
    name: str
    ok: bool
    detail: str
    severity: QualitySeverity = "error"

    @property
    def blocks_release(self) -> bool:
        return self.severity == "error"

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "ok": self.ok,
            "detail": self.detail,
            "severity": self.severity,
        }


@dataclass(frozen=True)
class QualityReport:
    output_path: Path
    checks: list[QualityCheck]
    expected_duration_sec: float | None = None
    actual_duration_sec: float | None = None
    production: dict[str, Any] | None = None

    @property
    def ok(self) -> bool:
        return all(check.ok or not check.blocks_release for check in self.checks)

    @property
    def has_warnings(self) -> bool:
        return any(not check.ok and not check.blocks_release for check in self.checks)

    def summary(self) -> str:
        passed = sum(1 for check in self.checks if check.ok)
        errors = len(self.failures())
        warnings = len(self.warnings())
        suffix = f", {errors} error(s), {warnings} warning(s)"
        return f"{passed}/{len(self.checks)} checks passed{suffix}"

    def failures(self) -> list[QualityCheck]:
        return [check for check in self.checks if not check.ok and check.blocks_release]

    def warnings(self) -> list[QualityCheck]:
        return [check for check in self.checks if not check.ok and not check.blocks_release]

    def to_dict(self) -> dict:
        return {
            "output_path": str(self.output_path),
            "ok": self.ok,
            "summary": self.summary(),
            "expected_duration_sec": self.expected_duration_sec,
            "actual_duration_sec": self.actual_duration_sec,
            "production": self.production,
            "checks": [check.to_dict() for check in self.checks],
            "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }


class QualityProbeError(RuntimeError):
    pass


_FFPROBE_TIMEOUT_SEC = 30
_FFMPEG_ANALYSIS_TIMEOUT_SEC = 600

_BLACK_RE = re.compile(
    r"black_start:(?P<start>[0-9.]+)\s+black_end:(?P<end>[0-9.]+)\s+black_duration:(?P<duration>[0-9.]+)"
)
_MAX_VOLUME_RE = re.compile(r"max_volume:\s+(?P<value>-?(?:inf|\d+(?:\.\d+)?))\s+dB")
_MEAN_VOLUME_RE = re.compile(r"mean_volume:\s+(?P<value>-?(?:inf|\d+(?:\.\d+)?))\s+dB")
_MIN_OUTPUT_SIZE_BYTES = 16 * 1024
_MIN_NON_SILENT_MAX_VOLUME_DB = -45.0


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
        ], expected_duration_sec=scene_list.total_duration_sec)

    output_size = output_path.stat().st_size

    data = _probe(output_path)
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = data.get("format", {})

    checks.append(QualityCheck(
        "output_exists",
        True,
        f"{output_size} bytes",
    ))
    checks.append(QualityCheck(
        "output_size",
        output_size >= _MIN_OUTPUT_SIZE_BYTES,
        f"{output_size} bytes, expected at least {_MIN_OUTPUT_SIZE_BYTES} bytes",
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
    checks.extend(_timing_alignment_checks(scene_list))

    expected = scene_list.output
    if video:
        expected_codec = {"h264": "h264", "h265": "hevc", "prores": "prores"}.get(expected.codec)
        if expected_codec is not None:
            checks.append(QualityCheck(
                "video_codec",
                video.get("codec_name") == expected_codec,
                f"{video.get('codec_name')}, expected {expected_codec}",
            ))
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

    format_name = str(fmt.get("format_name") or "")
    checks.append(QualityCheck(
        "container",
        "mp4" in format_name or "mov" in format_name,
        f"{format_name or 'unknown'}, expected mp4-compatible container",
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
            not black_segments,
            detail,
            severity="warning",
        ))

        max_volume = _volume_value(_MAX_VOLUME_RE, analysis)
        mean_volume = _volume_value(_MEAN_VOLUME_RE, analysis)
        checks.append(QualityCheck(
            "audio_peak",
            max_volume is not None and max_volume <= -0.1,
            f"max {_fmt_db(max_volume)}, mean {_fmt_db(mean_volume)}; clipping threshold -0.1 dB",
        ))
        checks.append(QualityCheck(
            "audio_silence",
            max_volume is not None and max_volume >= _MIN_NON_SILENT_MAX_VOLUME_DB,
            (
                f"max {_fmt_db(max_volume)}, mean {_fmt_db(mean_volume)}; "
                f"expected max >= {_MIN_NON_SILENT_MAX_VOLUME_DB:.1f} dB"
            ),
        ))

    return QualityReport(
        output_path,
        checks,
        expected_duration_sec=expected_duration,
        actual_duration_sec=actual_duration,
    )


def write_quality_report(report: QualityReport, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    return path


def default_quality_report_path(video_dir: Path) -> Path:
    return Path(video_dir) / "cache" / "qa" / "report.json"


def cue_alignment_state(scene_list: SceneList) -> dict[str, Any]:
    music = _cue_alignment_counts(scene_list.audio.music)
    sfx = _cue_alignment_counts(scene_list.audio.sound_effects)
    return {
        "anchored_music_cues": music,
        "anchored_sfx_cues": sfx,
        "anchored_total": music + sfx,
        "timing_locked": (music + sfx) > 0,
    }


def _timing_alignment_checks(scene_list: SceneList) -> list[QualityCheck]:
    scene_map = {scene.id: scene for scene in scene_list.scenes}
    clip_windows = _visual_clip_windows(scene_list)
    checks: list[QualityCheck] = []
    for index, cue in enumerate(scene_list.audio.music, start=1):
        check = _scene_range_alignment_check(
            kind="music",
            index=index,
            scene_map=scene_map,
            start_scene_id=cue.start_scene_id,
            end_scene_id=cue.end_scene_id or cue.start_scene_id,
            start_sec=cue.start_sec,
            duration_sec=cue.duration_sec,
            timing_source=cue.timing_source,
        )
        if check is not None:
            checks.append(check)
    for index, cue in enumerate(scene_list.audio.sound_effects, start=1):
        check = _clip_range_alignment_check(
            kind="sfx",
            index=index,
            clip_windows=clip_windows,
            start_clip_id=cue.start_clip_id,
            end_clip_id=cue.end_clip_id or cue.start_clip_id,
            start_sec=cue.start_sec,
            duration_sec=cue.duration_sec,
            timing_source=cue.timing_source,
        )
        if check is not None:
            checks.append(check)
    return checks


def _cue_alignment_counts(cues: list[Any]) -> int:
    count = 0
    for cue in cues:
        if getattr(cue, "start_scene_id", None) and getattr(cue, "timing_source", None) == "measured_voiceover":
            count += 1
        elif getattr(cue, "start_clip_id", None) and getattr(cue, "timing_source", None) == "measured_visual_clip":
            count += 1
    return count


def _scene_range_alignment_check(
    *,
    kind: str,
    index: int,
    scene_map: dict[str, Any],
    start_scene_id: str | None,
    end_scene_id: str | None,
    start_sec: float,
    duration_sec: float,
    timing_source: str | None,
) -> QualityCheck | None:
    if not start_scene_id or timing_source != "measured_voiceover":
        return None
    start_scene = scene_map.get(start_scene_id)
    end_scene = scene_map.get(end_scene_id)
    if start_scene is None or end_scene is None:
        return QualityCheck(
            f"{kind}_cue_alignment_{index:02d}",
            False,
            f"scene range {start_scene_id!r} -> {end_scene_id!r} does not exist in assembled scene timeline",
        )
    expected_duration = round(end_scene.start_sec + end_scene.duration_sec - start_scene.start_sec, 2)
    start_ok = abs(start_sec - start_scene.start_sec) <= 0.05
    duration_ok = abs(duration_sec - expected_duration) <= 0.05
    return QualityCheck(
        f"{kind}_cue_alignment_{index:02d}",
        start_ok and duration_ok,
        (
            f"scene range {start_scene_id} -> {end_scene_id}: "
            f"start {start_sec:.2f}s vs {start_scene.start_sec:.2f}s, "
            f"duration {duration_sec:.2f}s vs {expected_duration:.2f}s"
        ),
    )


def _clip_range_alignment_check(
    *,
    kind: str,
    index: int,
    clip_windows: dict[str, tuple[float, float]],
    start_clip_id: str | None,
    end_clip_id: str | None,
    start_sec: float,
    duration_sec: float,
    timing_source: str | None,
) -> QualityCheck | None:
    if not start_clip_id or timing_source != "measured_visual_clip":
        return None
    start = clip_windows.get(start_clip_id)
    end = clip_windows.get(end_clip_id)
    if start is None or end is None:
        return QualityCheck(
            f"{kind}_cue_alignment_{index:02d}",
            False,
            f"clip range {start_clip_id!r} -> {end_clip_id!r} does not exist in assembled visual timeline",
        )
    expected_duration = round(end[0] + end[1] - start[0], 2)
    start_ok = abs(start_sec - start[0]) <= 0.05
    duration_ok = abs(duration_sec - expected_duration) <= 0.05
    return QualityCheck(
        f"{kind}_cue_alignment_{index:02d}",
        start_ok and duration_ok,
        (
            f"clip range {start_clip_id} -> {end_clip_id}: "
            f"start {start_sec:.2f}s vs {start[0]:.2f}s, "
            f"duration {duration_sec:.2f}s vs {expected_duration:.2f}s"
        ),
    )


def _visual_clip_windows(scene_list: SceneList) -> dict[str, tuple[float, float]]:
    windows: dict[str, tuple[float, float]] = {}
    for scene in scene_list.scenes:
        cursor = scene.start_sec
        for index, clip in enumerate(scene.visuals, start=1):
            duration = float(clip.duration_sec or 0.0)
            clip_id = clip.id or f"{scene.id}_clip_{index:02d}"
            window = (round(cursor, 2), round(duration, 2))
            for key in _clip_id_lookup_keys(clip_id):
                windows[key] = window
            cursor += duration
    return windows


def _clip_id_lookup_keys(clip_id: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys((clip_id, clip_id.replace("-", "_"), clip_id.replace("_", "-"))))
