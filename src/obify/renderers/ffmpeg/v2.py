"""FFmpeg implementation for V2 scene render jobs."""

from __future__ import annotations

import subprocess
from pathlib import Path

from obify.renderers.ffmpeg.color import resolve_color_preset
from obify.renderers.ffmpeg.transitions import (
    resolve_transition_preset,
    transition_for_timed_boundary,
)
from obify.renderers.v2 import RenderJobRequest, RenderJobResult


IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm"}


class FFmpegV2Renderer:
    renderer = "ffmpeg"

    def __init__(self, ffmpeg_exe: str | None = None):
        self.ffmpeg_exe = ffmpeg_exe or "ffmpeg"

    def render_job(self, request: RenderJobRequest) -> RenderJobResult:
        output_path = request.output_path
        output_path.parent.mkdir(parents=True, exist_ok=True)
        duration = max(0.1, float(request.job.duration_sec or 0.1))
        raw_timed_clips = request.job.metadata.get("timed_clips")
        timed_clips = _timed_clips(request)
        if _has_timed_clip_metadata(raw_timed_clips) and not timed_clips:
            return RenderJobResult(
                request.job.job_id,
                output_path,
                False,
                self.renderer,
                "timed clip assets could not be resolved",
            )
        source_path = _source_asset_path(request)
        result = subprocess.run(
            _timed_segment_command(
                self.ffmpeg_exe,
                output_path,
                duration_sec=duration,
                timed_clips=timed_clips,
                metadata=request.job.metadata,
                scene_id=request.job.scene_id or request.job.job_id,
            )
            if timed_clips
            else _segment_command(
                self.ffmpeg_exe,
                output_path,
                duration_sec=duration,
                scene_id=request.job.scene_id or request.job.job_id,
                source_path=source_path,
                metadata=request.job.metadata,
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


def _timed_clips(request: RenderJobRequest) -> tuple[tuple[Path, float, dict], ...]:
    raw = request.job.metadata.get("timed_clips")
    if isinstance(raw, (list, tuple)):
        clips = _timed_clips_from_items(request, raw)
        if clips:
            return clips
    return ()


def _has_timed_clip_metadata(raw: object) -> bool:
    return isinstance(raw, (list, tuple)) and bool(raw)


def _timed_clips_from_items(request: RenderJobRequest, raw: list | tuple) -> tuple[tuple[Path, float, dict], ...]:
    supported = {".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mov", ".mkv", ".webm"}
    clips: list[tuple[Path, float, dict]] = []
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
        clips.append((path, duration, {str(key): value for key, value in item.items()}))
    return tuple(clips)


def _timed_segment_command(
    ffmpeg_exe: str,
    output_path: Path,
    *,
    duration_sec: float,
    timed_clips: tuple[tuple[Path, float, dict], ...],
    metadata: dict,
    scene_id: str,
) -> list[str]:
    duration = f"{duration_sec:.3f}"
    target_size = _output_frame_size(metadata)
    color_preset = resolve_color_preset(metadata.get("color_preset"))
    transition_preset = resolve_transition_preset(metadata.get("transition_preset"))
    args = [ffmpeg_exe, "-hide_banner", "-loglevel", "error", "-y"]
    for path, _clip_duration, _clip_metadata in timed_clips:
        if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
            args.extend(["-loop", "1", "-i", str(path)])
        else:
            args.extend(["-stream_loop", "-1", "-i", str(path)])
    audio_index = len(timed_clips)
    args.extend(["-f", "lavfi", "-t", duration, "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"])

    transitions = _timed_clip_transitions(
        timed_clips=timed_clips,
        scene_id=scene_id,
        preset_name=transition_preset.name,
    )
    filters: list[str] = []
    for index, (_path, clip_duration, _clip_metadata) in enumerate(timed_clips):
        label = f"v{index}"
        input_duration = clip_duration + (
            _SOFT_TRANSITION_DURATION_SEC if index > 0 and transitions[index - 1] == "soft" else 0.0
        )
        base_chain = _visual_base_filter_chain(
            duration_sec=clip_duration,
            scene_fade=False,
            output_size=target_size,
            color_filter=color_preset.filter_chain,
        )
        transition_chain = _timed_clip_fade_chain(
            duration_sec=input_duration,
            fade_in=index > 0 and transitions[index - 1] == "dark",
            fade_out=index < len(transitions) and transitions[index] == "dark",
        )
        filters.append(
            (
                f"[{index}:v:0]"
                f"{base_chain},format=yuv420p,trim=duration={input_duration:.3f},setpts=PTS-STARTPTS"
                f"{transition_chain}"
                f"[{label}]"
            )
        )
    filters.extend(_timed_clip_composition_filters(timed_clips=timed_clips, transitions=transitions))
    filters.append("[vbase]format=yuv420p[vout]")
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
    metadata: dict,
) -> list[str]:
    duration = f"{duration_sec:.3f}"
    target_size = _output_frame_size(metadata)
    color_preset = resolve_color_preset(metadata.get("color_preset"))
    transition_preset = resolve_transition_preset(metadata.get("transition_preset"))
    base_chain = _visual_base_filter_chain(
        duration_sec=duration_sec,
        scene_fade=transition_preset.name == "dark",
        output_size=target_size,
        color_filter=color_preset.filter_chain,
    )
    video_filter = f"{base_chain},format=yuv420p"
    if source_path is not None and source_path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
        source_args = ["-loop", "1", "-i", str(source_path)]
        filters = ["-vf", video_filter]
    elif source_path is not None and source_path.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm"}:
        source_args = ["-stream_loop", "-1", "-i", str(source_path)]
        filters = ["-vf", video_filter, "-map", "0:v:0", "-map", "1:a:0"]
    else:
        target_width, target_height = target_size
        source_args = ["-f", "lavfi", "-i", f"color=c={_scene_color(scene_id)}:s={target_width}x{target_height}:r=30:d={duration}"]
        filters = ["-vf", video_filter]
    return [
        ffmpeg_exe, "-hide_banner", "-loglevel", "error", "-y", *source_args,
        "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
        "-t", duration, *filters, "-shortest", "-c:v", "libx264", "-preset", "veryfast",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", str(output_path),
    ]


_SOFT_TRANSITION_DURATION_SEC = 0.18


def _timed_clip_transitions(
    *,
    timed_clips: tuple[tuple[Path, float, dict], ...],
    scene_id: str,
    preset_name: str,
) -> tuple[str, ...]:
    resolution = resolve_transition_preset(preset_name)
    transitions: list[str] = []
    for index, (_path, left_duration, left_metadata) in enumerate(timed_clips[:-1]):
        _right_path, right_duration, right_metadata = timed_clips[index + 1]
        transition = transition_for_timed_boundary(
            resolution,
            scene_id=scene_id,
            left_clip_id=left_metadata.get("clip_id", index),
            right_clip_id=right_metadata.get("clip_id", index + 1),
        )
        if left_duration < 1.0 or right_duration < 1.0:
            transition = "cut"
        transitions.append(transition)
    return tuple(transitions)


def _timed_clip_fade_chain(*, duration_sec: float, fade_in: bool, fade_out: bool) -> str:
    if duration_sec < 1.0 or not (fade_in or fade_out):
        return ""
    fade_duration = min(0.16, duration_sec / 5)
    parts: list[str] = []
    if fade_in:
        parts.append(f"fade=t=in:st=0:d={fade_duration:.3f}")
    if fade_out:
        start = max(0.0, duration_sec - fade_duration)
        parts.append(f"fade=t=out:st={start:.3f}:d={fade_duration:.3f}")
    if not parts:
        return ""
    return "," + ",".join(parts)


def _timed_clip_composition_filters(
    *,
    timed_clips: tuple[tuple[Path, float, dict], ...], transitions: tuple[str, ...]
) -> list[str]:
    current_label = "v0"
    current_duration = timed_clips[0][1]
    filters: list[str] = []
    for index, transition in enumerate(transitions, start=1):
        right_label = f"v{index}"
        right_duration = timed_clips[index][1]
        output_label = f"mix{index}"
        if transition == "soft":
            offset = max(0.0, current_duration - _SOFT_TRANSITION_DURATION_SEC)
            filters.append(
                f"[{current_label}][{right_label}]xfade=transition=fade:duration="
                f"{_SOFT_TRANSITION_DURATION_SEC:.3f}:offset={offset:.3f}[{output_label}]"
            )
            current_duration += right_duration
        else:
            filters.append(f"[{current_label}][{right_label}]concat=n=2:v=1:a=0[{output_label}]")
            current_duration += right_duration
        current_label = output_label
    filters.append(f"[{current_label}]null[vbase]")
    return filters


def _source_asset_path(request: RenderJobRequest) -> Path | None:
    for asset_id in request.job.input_asset_ids:
        path = request.context.artifacts.get(asset_id)
        if path is not None and path.exists() and path.suffix.lower() in IMAGE_EXTENSIONS | VIDEO_EXTENSIONS:
            return path
    return None




def _output_frame_size(metadata: dict) -> tuple[int, int]:
    output_spec = metadata.get("output_spec") if isinstance(metadata, dict) else None
    if isinstance(output_spec, dict):
        width = _positive_int(output_spec.get("width"))
        height = _positive_int(output_spec.get("height"))
        if width is not None and height is not None:
            return width, height
    return 1280, 720


def _positive_int(value: object) -> int | None:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _visual_base_filter_chain(
    *,
    duration_sec: float,
    scene_fade: bool = True,
    output_size: tuple[int, int] | None = None,
    color_filter: str | None = None,
) -> str:
    target_width, target_height = output_size or (1280, 720)
    chain = f"scale={target_width}:{target_height}:force_original_aspect_ratio=increase,crop={target_width}:{target_height},setsar=1"
    if scene_fade:
        chain = _with_scene_fade(chain, max(0.1, float(duration_sec or 0.1)))
    if color_filter:
        chain = f"{chain},{color_filter}"
    return chain


def _with_scene_fade(chain: str, duration_sec: float) -> str:
    fade_in = min(0.18, duration_sec / 4)
    fade_out = min(0.22, duration_sec / 4)
    fade_out_start = max(0.0, duration_sec - fade_out)
    return f"{chain},fade=t=in:st=0:d={fade_in:.3f},fade=t=out:st={fade_out_start:.3f}:d={fade_out:.3f}"


def _scene_color(scene_id: str) -> str:
    palette = ("0x172033", "0x1f2a24", "0x2a1f2d", "0x2b2617", "0x1d2b2f")
    return palette[sum(ord(char) for char in scene_id) % len(palette)]
