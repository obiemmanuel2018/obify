from __future__ import annotations

from pathlib import Path
from typing import Iterable

from obify.core.models import MotionVisual, OutputSettings, Scene, SceneList, StillVisual

DEFAULT_TRANSITION_SEC = 0.5
PIX_FMT = "yuv420p"
CODEC_MAP = {"h264": "libx264"}


def _video_input_args(scene: Scene) -> list[str]:
    """ffmpeg input flags for a single scene's video source."""
    if isinstance(scene.visual, StillVisual):
        return ["-loop", "1", "-t", _fmt(scene.duration_sec),
                "-i", scene.visual.path.as_posix()]
    if isinstance(scene.visual, MotionVisual):
        if scene.visual.fit == "loop":
            return ["-stream_loop", "-1", "-t", _fmt(scene.duration_sec),
                    "-i", scene.visual.path.as_posix()]
        if scene.visual.fit == "trim":
            return ["-t", _fmt(scene.duration_sec),
                    "-i", scene.visual.path.as_posix()]
        if scene.visual.fit == "stretch":
            raise NotImplementedError(
                "MotionVisual fit=stretch is not supported by FFmpegRenderer."
            )
    raise NotImplementedError(f"unknown visual: {scene.visual!r}")


def _audio_input_args(scene: Scene) -> list[str]:
    return ["-i", scene.voiceover_path.as_posix()]


def _fmt(x: float) -> str:
    """Compact float formatting for ffmpeg args."""
    return f"{x:g}"


def _per_input_video_filter(idx: int, scene: Scene, output: OutputSettings) -> str:
    """Normalise size/SAR/fps and apply ken-burns if a still requests it."""
    base = (
        f"[{idx}:v]scale={output.width}:{output.height}:force_original_aspect_ratio=decrease,"
        f"pad={output.width}:{output.height}:(ow-iw)/2:(oh-ih)/2,"
        f"setsar=1,fps={output.framerate}"
    )
    if isinstance(scene.visual, StillVisual) and scene.visual.ken_burns is not None:
        from obify.renderers.ffmpeg.kenburns import kenburns_filter
        frames = max(1, int(round(scene.duration_sec * output.framerate)))
        kb = kenburns_filter(
            scene.visual.ken_burns,
            frames=frames, width=output.width, height=output.height,
        )
        return f"{base},{kb}[v{idx}]"
    return f"{base}[v{idx}]"


def _video_chain(n_scenes: int) -> tuple[list[str], str]:
    """Produce filter chunks that concat n video streams [v0]..[v{n-1}] -> [vout]."""
    if n_scenes == 1:
        return [f"[v0]null[vout]"], "[vout]"
    refs = "".join(f"[v{i}]" for i in range(n_scenes))
    return [f"{refs}concat=n={n_scenes}:v=1:a=0[vout]"], "[vout]"


def _audio_chain(n_scenes: int, vo_input_offset: int) -> tuple[list[str], str]:
    """Concat VO audio streams. vo_input_offset = index of first VO -i in inputs."""
    if n_scenes == 1:
        return [f"[{vo_input_offset}:a]anull[aout]"], "[aout]"
    refs = "".join(f"[{vo_input_offset + i}:a]" for i in range(n_scenes))
    return [f"{refs}concat=n={n_scenes}:v=0:a=1[aout]"], "[aout]"


def build_command(scene_list: SceneList, output_path: Path) -> list[str]:
    cmd: list[str] = ["ffmpeg", "-y"]

    # Inputs: all video sources first, then all audio sources.
    for scene in scene_list.scenes:
        cmd.extend(_video_input_args(scene))
    vo_offset = len(scene_list.scenes)  # index of the first VO input
    for scene in scene_list.scenes:
        cmd.extend(_audio_input_args(scene))

    # filter_complex chunks
    chunks: list[str] = []
    for i, scene in enumerate(scene_list.scenes):
        chunks.append(_per_input_video_filter(i, scene, scene_list.output))
    v_chunks, v_label = _video_chain(len(scene_list.scenes))
    a_chunks, a_label = _audio_chain(len(scene_list.scenes), vo_offset)
    chunks.extend(v_chunks)
    chunks.extend(a_chunks)

    cmd.extend(["-filter_complex", ";".join(chunks)])
    cmd.extend(["-map", v_label, "-map", a_label])

    # Output flags
    codec = CODEC_MAP[scene_list.output.codec]
    cmd.extend([
        "-c:v", codec,
        "-pix_fmt", PIX_FMT,
        "-r", str(scene_list.output.framerate),
        "-c:a", "aac",
        "-b:a", "192k",
        "-t", _fmt(scene_list.total_duration_sec),
        output_path.as_posix(),
    ])
    return cmd
