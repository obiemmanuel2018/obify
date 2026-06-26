"""FFmpeg implementation for V2 scene render jobs."""

from __future__ import annotations

import subprocess
from pathlib import Path

from obify.renderers.v2 import RenderJobRequest, RenderJobResult


class FFmpegV2Renderer:
    renderer = "ffmpeg"

    def __init__(self, ffmpeg_exe: str | None = None):
        self.ffmpeg_exe = ffmpeg_exe or "ffmpeg"

    def render_job(self, request: RenderJobRequest) -> RenderJobResult:
        output_path = request.output_path
        output_path.parent.mkdir(parents=True, exist_ok=True)
        duration = max(0.1, float(request.job.duration_sec or 0.1))
        timed_clips = _timed_clips(request)
        source_path = _source_asset_path(request)
        result = subprocess.run(
            _timed_segment_command(self.ffmpeg_exe, output_path, duration_sec=duration, timed_clips=timed_clips)
            if timed_clips
            else _segment_command(
                self.ffmpeg_exe,
                output_path,
                duration_sec=duration,
                scene_id=request.job.scene_id or request.job.job_id,
                source_path=source_path,
            ),
            capture_output=True,
            text=True,
        )
        if result.returncode != 0 or not output_path.exists():
            detail = result.stderr.strip() or f"ffmpeg did not create output: {output_path}"
            return RenderJobResult(request.job.job_id, output_path, False, self.renderer, detail)
        if timed_clips:
            message = f"ffmpeg v2 scene rendered from {len(timed_clips)} timed clips"
        elif source_path:
            message = f"ffmpeg v2 segment rendered from {source_path.name}"
        else:
            message = "ffmpeg v2 segment rendered from fallback color"
        return RenderJobResult(request.job.job_id, output_path, True, self.renderer, message)


def _timed_clips(request: RenderJobRequest) -> tuple[tuple[Path, float], ...]:
    raw = request.job.metadata.get("timed_clips")
    if not isinstance(raw, (list, tuple)):
        return ()
    supported = {".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mov", ".mkv", ".webm"}
    clips: list[tuple[Path, float]] = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("asset_id"), str):
            return ()
        path = request.context.artifacts.get(item["asset_id"])
        if path is None or not path.exists() or path.suffix.lower() not in supported:
            return ()
        try:
            duration = float(item.get("end_sec", 0.0)) - float(item.get("start_sec", 0.0))
        except (TypeError, ValueError):
            return ()
        if duration <= 0:
            return ()
        clips.append((path, duration))
    return tuple(clips)


def _timed_segment_command(
    ffmpeg_exe: str,
    output_path: Path,
    *,
    duration_sec: float,
    timed_clips: tuple[tuple[Path, float], ...],
) -> list[str]:
    duration = f"{duration_sec:.3f}"
    args = [ffmpeg_exe, "-hide_banner", "-loglevel", "error", "-y"]
    for path, _clip_duration in timed_clips:
        if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
            args.extend(["-loop", "1", "-i", str(path)])
        else:
            args.extend(["-stream_loop", "-1", "-i", str(path)])
    audio_index = len(timed_clips)
    args.extend(["-f", "lavfi", "-t", duration, "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"])

    filters: list[str] = []
    labels: list[str] = []
    for index, (_path, clip_duration) in enumerate(timed_clips):
        label = f"v{index}"
        labels.append(f"[{label}]")
        filters.append(
            (
                f"[{index}:v:0]"
                "scale=1280:720:force_original_aspect_ratio=decrease,"
                "pad=1280:720:(ow-iw)/2:(oh-ih)/2,"
                f"format=yuv420p,trim=duration={clip_duration:.3f},setpts=PTS-STARTPTS"
                f"[{label}]"
            )
        )
    filters.append(f"{''.join(labels)}concat=n={len(labels)}:v=1:a=0[vout]")
    return [
        *args,
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[vout]",
        "-map",
        f"{audio_index}:a:0",
        "-t",
        duration,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-movflags",
        "+faststart",
        str(output_path),
    ]


def _segment_command(
    ffmpeg_exe: str,
    output_path: Path,
    *,
    duration_sec: float,
    scene_id: str,
    source_path: Path | None,
) -> list[str]:
    duration = f"{duration_sec:.3f}"
    if source_path is not None and source_path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
        source_args = ["-loop", "1", "-i", str(source_path)]
        filters = ["-vf", "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,format=yuv420p"]
    elif source_path is not None and source_path.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm"}:
        source_args = ["-stream_loop", "-1", "-i", str(source_path)]
        filters = ["-vf", "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,format=yuv420p", "-map", "0:v:0", "-map", "1:a:0"]
    else:
        source_args = ["-f", "lavfi", "-i", f"color=c={_scene_color(scene_id)}:s=1280x720:r=30:d={duration}"]
        filters = []
    return [
        ffmpeg_exe, "-hide_banner", "-loglevel", "error", "-y", *source_args,
        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
        "-t", duration, *filters, "-shortest", "-c:v", "libx264", "-preset", "veryfast",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", str(output_path),
    ]


def _source_asset_path(request: RenderJobRequest) -> Path | None:
    supported = {".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mov", ".mkv", ".webm"}
    for asset_id in request.job.input_asset_ids:
        path = request.context.artifacts.get(asset_id)
        if path is not None and path.exists() and path.suffix.lower() in supported:
            return path
    return None


def _scene_color(scene_id: str) -> str:
    palette = ("0x172033", "0x1f2a24", "0x2a1f2d", "0x2b2617", "0x1d2b2f")
    return palette[sum(ord(char) for char in scene_id) % len(palette)]
