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
    preview: dict[str, Any] | None = None
    creative: dict[str, Any] | None = None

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
            "preview": self.preview,
            "creative": self.creative,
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
_YAVG_RE = re.compile(r"YAVG[=:](?P<value>\d+(?:\.\d+)?)")
_MAX_VOLUME_RE = re.compile(r"max_volume:\s+(?P<value>-?(?:inf|\d+(?:\.\d+)?))\s+dB")
_MEAN_VOLUME_RE = re.compile(r"mean_volume:\s+(?P<value>-?(?:inf|\d+(?:\.\d+)?))\s+dB")
_MIN_OUTPUT_SIZE_BYTES = 16 * 1024
_MIN_NON_SILENT_MAX_VOLUME_DB = -45.0
_AUDIO_STREAM_DURATION_TOLERANCE_SEC = 0.35
_VIDEO_STREAM_DURATION_TOLERANCE_SEC = 0.35
_AUDIO_MEAN_TARGET_MIN_DB = -28.0
_AUDIO_MEAN_TARGET_MAX_DB = -10.0
_PREVIEW_TIMEOUT_SEC = 120
_DEFAULT_PREVIEW_FRAMES = 12
_DESIGNED_DARK_YAVG_THRESHOLD = 4.0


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


def _float_or_none(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int_or_none(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _stream_duration(stream: dict) -> float | None:
    return _float_or_none(stream.get("duration"))


def _format_bitrate(value: int | None) -> str:
    if value is None:
        return "unknown"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.2f} Mbps"
    if value >= 1_000:
        return f"{value / 1_000:.1f} kbps"
    return f"{value} bps"


def _minimum_video_bitrate(width: int, height: int) -> int:
    pixels = width * height
    if pixels >= 3840 * 2160:
        return 12_000_000
    if pixels >= 2560 * 1440:
        return 6_000_000
    if pixels >= 1920 * 1080:
        return 3_500_000
    if pixels >= 1280 * 720:
        return 1_800_000
    return 900_000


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


def _non_edge_black_segments(
    segments: list[tuple[float, float, float]],
    *,
    total_duration_sec: float | None,
) -> list[tuple[float, float, float]]:
    if total_duration_sec is None:
        return segments
    result: list[tuple[float, float, float]] = []
    for start, end, duration in segments:
        starts_at_edge = start <= 0.75
        ends_at_edge = end >= total_duration_sec - 0.75
        if starts_at_edge or ends_at_edge:
            continue
        result.append((start, end, duration))
    return result


def _true_black_segments(
    path: Path,
    segments: list[tuple[float, float, float]],
) -> list[tuple[float, float, float]]:
    result: list[tuple[float, float, float]] = []
    for start, end, duration in segments:
        yavg = _segment_average_luma(path, start_sec=start, duration_sec=duration)
        if yavg is None or yavg <= _DESIGNED_DARK_YAVG_THRESHOLD:
            result.append((start, end, duration))
    return result


def _segment_average_luma(path: Path, *, start_sec: float, duration_sec: float) -> float | None:
    sample_duration = max(0.2, min(duration_sec, 2.0))
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        "-ss",
        f"{start_sec:.3f}",
        "-t",
        f"{sample_duration:.3f}",
        "-i",
        str(path),
        "-vf",
        "scale=160:-1,signalstats,metadata=print",
        "-an",
        "-f",
        "null",
        "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=_PREVIEW_TIMEOUT_SEC)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    values = [float(match.group("value")) for match in _YAVG_RE.finditer(proc.stderr)]
    if not values:
        return None
    return sum(values) / len(values)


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

    actual_duration = _float_or_none(fmt.get("duration"))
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

    if video:
        video_duration = _stream_duration(video) or actual_duration
        checks.append(QualityCheck(
            "video_duration",
            (
                video_duration is not None
                and abs(video_duration - expected_duration) <= _VIDEO_STREAM_DURATION_TOLERANCE_SEC
            ),
            (
                f"{video_duration:.3f}s, expected {expected_duration:.3f}s"
                if video_duration is not None
                else f"unknown, expected {expected_duration:.3f}s"
            ),
        ))

        actual_w = int(video.get("width", 0))
        actual_h = int(video.get("height", 0))
        minimum_bitrate = _minimum_video_bitrate(actual_w, actual_h)
        video_bitrate = _int_or_none(video.get("bit_rate")) or _int_or_none(fmt.get("bit_rate"))
        checks.append(QualityCheck(
            "video_bitrate",
            video_bitrate is not None and video_bitrate >= minimum_bitrate,
            (
                f"{_format_bitrate(video_bitrate)}, expected at least "
                f"{_format_bitrate(minimum_bitrate)} for {actual_w}x{actual_h}"
            ),
            severity="warning",
        ))

    if audio:
        audio_duration = _stream_duration(audio) or actual_duration
        checks.append(QualityCheck(
            "audio_duration",
            (
                audio_duration is not None
                and abs(audio_duration - expected_duration) <= _AUDIO_STREAM_DURATION_TOLERANCE_SEC
            ),
            (
                f"{audio_duration:.3f}s, expected {expected_duration:.3f}s"
                if audio_duration is not None
                else f"unknown, expected {expected_duration:.3f}s"
            ),
        ))

    if video and audio:
        analysis = _playback_analysis(output_path)
        black_segments = _non_edge_black_segments(
            _black_segments(analysis),
            total_duration_sec=actual_duration,
        )
        black_segments = _true_black_segments(output_path, black_segments)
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
            "audio_loudness_window",
            (
                mean_volume is not None
                and _AUDIO_MEAN_TARGET_MIN_DB <= mean_volume <= _AUDIO_MEAN_TARGET_MAX_DB
            ),
            (
                f"mean {_fmt_db(mean_volume)}, expected roughly "
                f"{_AUDIO_MEAN_TARGET_MIN_DB:.0f} to {_AUDIO_MEAN_TARGET_MAX_DB:.0f} dB"
            ),
            severity="warning",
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
        preview=_preview_payload(
            scene_list=scene_list,
            output_path=output_path,
            output_size=output_size,
            format_info=fmt,
            video=video,
            audio=audio,
            checks=checks,
            actual_duration_sec=actual_duration,
        ),
        creative=_creative_feedback(checks, scene_list, preview=None),
    )


def write_quality_report(report: QualityReport, path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    return path


def default_quality_report_path(video_dir: Path) -> Path:
    return Path(video_dir) / "cache" / "qa" / "report.json"


def default_quality_preview_dir(video_dir: Path) -> Path:
    return Path(video_dir) / "cache" / "qa" / "previews"


def create_quality_preview_artifacts(
    output_path: Path,
    scene_list: SceneList,
    preview_dir: Path,
    *,
    max_frames: int = _DEFAULT_PREVIEW_FRAMES,
) -> dict[str, Any]:
    preview_dir = Path(preview_dir)
    preview_dir.mkdir(parents=True, exist_ok=True)
    output_path = Path(output_path)

    frames: list[dict[str, Any]] = []
    errors: list[str] = []
    for index, point in enumerate(_review_frame_points(scene_list, max_frames=max_frames), start=1):
        frame_path = preview_dir / f"frame_{index:03d}.jpg"
        command = [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{point['timestamp_sec']:.3f}",
            "-i",
            str(output_path),
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(frame_path),
        ]
        error = _run_preview_command(command)
        if error:
            errors.append(f"{frame_path.name}: {error}")
            continue
        if frame_path.exists():
            frames.append({
                "path": str(frame_path),
                "timestamp_sec": point["timestamp_sec"],
                "scene_id": point["scene_id"],
                "label": f"{point['scene_id']} @ {point['timestamp_sec']:.2f}s",
            })
        else:
            errors.append(f"{frame_path.name}: ffmpeg did not create preview frame")

    contact_sheet = preview_dir / "contact_sheet.jpg"
    sheet_error = _create_contact_sheet(output_path, scene_list, contact_sheet)
    if sheet_error:
        errors.append(f"{contact_sheet.name}: {sheet_error}")

    return {
        "directory": str(preview_dir),
        "frames": frames,
        "contact_sheet": str(contact_sheet) if contact_sheet.exists() else None,
        "errors": errors,
    }


def refresh_creative_feedback(report: QualityReport, scene_list: SceneList) -> QualityReport:
    return QualityReport(
        output_path=report.output_path,
        checks=report.checks,
        expected_duration_sec=report.expected_duration_sec,
        actual_duration_sec=report.actual_duration_sec,
        production=report.production,
        preview=report.preview,
        creative=_creative_feedback(report.checks, scene_list, preview=report.preview),
    )


def cue_alignment_state(scene_list: SceneList) -> dict[str, Any]:
    music = _cue_alignment_counts(scene_list.audio.music)
    sfx = _cue_alignment_counts(scene_list.audio.sound_effects)
    ambience = _cue_alignment_counts(scene_list.audio.ambience)
    return {
        "anchored_music_cues": music,
        "anchored_sfx_cues": sfx,
        "anchored_ambience_cues": ambience,
        "anchored_total": music + sfx + ambience,
        "timing_locked": (music + sfx + ambience) > 0,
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
    for index, cue in enumerate(scene_list.audio.ambience, start=1):
        check = _scene_range_alignment_check(
            kind="ambience",
            index=index,
            scene_map=scene_map,
            start_scene_id=cue.start_scene_id,
            end_scene_id=cue.end_scene_id or cue.start_scene_id,
            start_sec=cue.start_sec,
            duration_sec=cue.duration_sec,
            timing_source=cue.timing_source,
            starts_before_scene_sec=cue.starts_before_scene_sec,
            ends_after_scene_sec=cue.ends_after_scene_sec,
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
    starts_before_scene_sec: float = 0.0,
    ends_after_scene_sec: float = 0.0,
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
    episode_end = max(
        (scene.start_sec + scene.duration_sec for scene in scene_map.values()),
        default=0.0,
    )
    expected_start = max(0.0, start_scene.start_sec - starts_before_scene_sec)
    expected_end = min(
        episode_end,
        end_scene.start_sec + end_scene.duration_sec + ends_after_scene_sec,
    )
    expected_duration = round(expected_end - expected_start, 2)
    start_ok = abs(start_sec - expected_start) <= 0.05
    duration_ok = abs(duration_sec - expected_duration) <= 0.05
    return QualityCheck(
        f"{kind}_cue_alignment_{index:02d}",
        start_ok and duration_ok,
        (
            f"scene range {start_scene_id} -> {end_scene_id}: "
            f"start {start_sec:.2f}s vs {expected_start:.2f}s, "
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


def _creative_feedback(
    checks: list[QualityCheck],
    scene_list: SceneList,
    *,
    preview: dict[str, Any] | None,
) -> dict[str, Any]:
    failures = [check for check in checks if not check.ok and check.blocks_release]
    warnings = [check for check in checks if not check.ok and not check.blocks_release]
    suggestions = _quality_suggestions(failures, warnings, scene_list, preview=preview)
    score = max(0, 100 - (len(failures) * 18) - (len(warnings) * 5))
    if failures:
        review_level = "fix_before_publish"
    elif warnings or _preview_errors(preview):
        review_level = "review_recommended"
    else:
        review_level = "publish_ready"
    return {
        "score": score,
        "review_level": review_level,
        "summary": _creative_summary(score, review_level, len(failures), len(warnings)),
        "suggestions": suggestions,
    }


def _creative_summary(score: int, review_level: str, failures: int, warnings: int) -> str:
    if review_level == "publish_ready":
        return f"Creative QA score {score}/100: render is ready for final human review."
    if review_level == "review_recommended":
        return f"Creative QA score {score}/100: review {warnings} warning(s) before publishing."
    return f"Creative QA score {score}/100: fix {failures} blocking issue(s) before publishing."


def _quality_suggestions(
    failures: list[QualityCheck],
    warnings: list[QualityCheck],
    scene_list: SceneList,
    *,
    preview: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    by_name = {check.name: check for check in failures + warnings}
    suggestions: list[dict[str, Any]] = []
    for name in _suggestion_order():
        check = by_name.get(name)
        if check is None:
            continue
        suggestions.append(_suggestion_for_check(check, scene_list))
    preview_errors = _preview_errors(preview)
    if preview_errors:
        suggestions.append({
            "priority": "medium",
            "area": "review",
            "title": "Regenerate QA preview frames",
            "detail": "; ".join(preview_errors[:3]),
            "action": "Run `obify qa` again after confirming ffmpeg can extract frames.",
        })
    if not suggestions:
        suggestions.append({
            "priority": "low",
            "area": "review",
            "title": "Watch the contact sheet and final render",
            "detail": f"{len(scene_list.scenes)} scene(s), {scene_list.total_duration_sec:.2f}s total.",
            "action": "Open cache/qa/previews/contact_sheet.jpg and scan scene continuity before upload.",
        })
    return suggestions


def _suggestion_order() -> tuple[str, ...]:
    return (
        "output_exists",
        "output_size",
        "video_stream",
        "audio_stream",
        "duration",
        "video_duration",
        "audio_duration",
        "resolution",
        "framerate",
        "video_codec",
        "audio_codec",
        "pixel_format",
        "container",
        "audio_peak",
        "audio_silence",
        "black_frames",
        "video_bitrate",
        "audio_loudness_window",
    )


def _suggestion_for_check(check: QualityCheck, scene_list: SceneList) -> dict[str, Any]:
    priority = "high" if check.blocks_release else "medium"
    catalog = {
        "output_exists": ("render", "Render output is missing", "Run `obify build` to create the final MP4."),
        "output_size": ("render", "Rendered file is too small", "Rerender with ffmpeg and inspect the output file."),
        "video_stream": ("render", "Video stream is missing", "Rerender the video; the output has no playable video track."),
        "audio_stream": ("audio", "Audio stream is missing", "Check voiceover/music inputs, then rerender."),
        "duration": ("timing", "Final duration does not match the plan", "Rerender from the current manifest and inspect scene timing."),
        "video_duration": ("timing", "Video stream duration is off", "Review scene durations and rerender from the current manifest."),
        "audio_duration": ("audio", "Audio stream duration is off", "Review audio cue alignment and rerender."),
        "resolution": ("render", "Output resolution is wrong", "Fix manifest output resolution or renderer settings, then rerender."),
        "framerate": ("render", "Output framerate is wrong", "Fix manifest framerate or renderer settings, then rerender."),
        "video_codec": ("render", "Video codec is not publish-ready", "Render with the configured delivery codec."),
        "audio_codec": ("audio", "Audio codec is not publish-ready", "Render with AAC audio for MP4 delivery."),
        "pixel_format": ("render", "Pixel format may not play everywhere", "Render with yuv420p for broad playback compatibility."),
        "container": ("render", "Container is not MP4-compatible", "Render to an MP4-compatible container."),
        "audio_peak": ("audio", "Audio is clipping or too hot", "Lower voice/music/SFX gain or rerun the mastered audio chain."),
        "audio_silence": ("audio", "Audio is effectively silent", "Check voiceover paths, music/SFX mix, and audio filter graph."),
        "black_frames": ("visual", "Unexpected black section detected", "Open the contact sheet and review the reported timestamp range."),
        "video_bitrate": ("visual", "Video bitrate may be too low", "Increase render bitrate or CRF quality for sharper final output."),
        "audio_loudness_window": ("audio", "Audio loudness needs review", "Listen to the final mix and adjust gain if narration feels buried or harsh."),
    }
    area, title, action = catalog.get(
        check.name,
        ("review", f"Review {check.name}", "Inspect the QA report and rerun the affected stage."),
    )
    detail = check.detail
    if check.name in {"duration", "video_duration", "audio_duration"}:
        detail = f"{detail}; expected timeline has {len(scene_list.scenes)} scene(s)"
    return {
        "priority": priority,
        "area": area,
        "title": title,
        "detail": detail,
        "action": action,
    }


def _preview_errors(preview: dict[str, Any] | None) -> list[str]:
    if not isinstance(preview, dict):
        return []
    artifacts = preview.get("artifacts")
    if not isinstance(artifacts, dict):
        return []
    errors = artifacts.get("errors")
    if not isinstance(errors, list):
        return []
    return [str(error) for error in errors if error]


def _review_frame_points(scene_list: SceneList, *, max_frames: int) -> list[dict[str, Any]]:
    points: list[dict[str, Any]] = []
    for scene in scene_list.scenes:
        if scene.duration_sec <= 0:
            continue
        if scene.duration_sec <= 0.2:
            timestamp = scene.start_sec + (scene.duration_sec / 2)
        else:
            timestamp = scene.start_sec + min(max(scene.duration_sec / 2, 0.1), scene.duration_sec - 0.1)
        points.append({
            "scene_id": scene.id,
            "timestamp_sec": round(timestamp, 3),
        })
    if max_frames <= 0 or len(points) <= max_frames:
        return points
    if max_frames == 1:
        return [points[len(points) // 2]]
    step = (len(points) - 1) / (max_frames - 1)
    sampled_indexes = [round(index * step) for index in range(max_frames)]
    sampled: list[dict[str, Any]] = []
    seen: set[int] = set()
    for index in sampled_indexes:
        if index in seen:
            continue
        seen.add(index)
        sampled.append(points[index])
    return sampled


def _run_preview_command(command: list[str]) -> str | None:
    try:
        proc = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=_PREVIEW_TIMEOUT_SEC,
        )
    except FileNotFoundError:
        return "ffmpeg binary not found on PATH"
    except subprocess.TimeoutExpired:
        return f"ffmpeg preview generation timed out after {_PREVIEW_TIMEOUT_SEC}s"
    if proc.returncode != 0:
        return proc.stderr.strip() or "ffmpeg preview generation failed"
    return None


def _create_contact_sheet(
    output_path: Path,
    scene_list: SceneList,
    contact_sheet: Path,
) -> str | None:
    total_duration = max(scene_list.total_duration_sec, 0.1)
    interval = max(total_duration / _DEFAULT_PREVIEW_FRAMES, 0.25)
    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(output_path),
        "-vf",
        f"fps=1/{interval:.3f},scale=320:-1,tile=3x4",
        "-frames:v",
        "1",
        str(contact_sheet),
    ]
    return _run_preview_command(command)


def _preview_payload(
    *,
    scene_list: SceneList,
    output_path: Path,
    output_size: int,
    format_info: dict[str, Any],
    video: dict[str, Any] | None,
    audio: dict[str, Any] | None,
    checks: list[QualityCheck],
    actual_duration_sec: float | None,
) -> dict[str, Any]:
    failing = [check for check in checks if not check.ok]
    return {
        "output": {
            "path": str(output_path),
            "size_bytes": output_size,
            "duration_sec": actual_duration_sec,
            "format": format_info.get("format_name"),
            "bitrate": _format_bitrate(_int_or_none(format_info.get("bit_rate"))),
        },
        "video": _stream_preview(video),
        "audio": _stream_preview(audio),
        "timeline": {
            "scenes": len(scene_list.scenes),
            "expected_duration_sec": scene_list.total_duration_sec,
            "visual_clips": sum(len(scene.visuals) for scene in scene_list.scenes),
            "music_cues": len(scene_list.audio.music),
            "sound_effect_cues": len(scene_list.audio.sound_effects),
            "ambience_cues": len(scene_list.audio.ambience),
        },
        "attention": [
            {
                "name": check.name,
                "severity": check.severity,
                "detail": check.detail,
            }
            for check in failing
        ],
    }


def _stream_preview(stream: dict[str, Any] | None) -> dict[str, Any] | None:
    if stream is None:
        return None
    preview: dict[str, Any] = {
        "codec": stream.get("codec_name"),
        "duration_sec": _stream_duration(stream),
        "bitrate": _format_bitrate(_int_or_none(stream.get("bit_rate"))),
    }
    if stream.get("codec_type") == "video":
        preview.update({
            "resolution": (
                f"{stream.get('width')}x{stream.get('height')}"
                if stream.get("width") and stream.get("height")
                else None
            ),
            "framerate": _fps(stream),
            "pixel_format": stream.get("pix_fmt"),
        })
    return preview
