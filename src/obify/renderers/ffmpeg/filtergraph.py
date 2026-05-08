from __future__ import annotations

import subprocess as _sp
import tempfile
from pathlib import Path
from typing import Iterable

from obify.core.models import IntroOutro, MotionVisual, OutputSettings, Scene, SceneList, StillVisual, VisualClip
from obify.renderers.ffmpeg.audio import music_chunk

DEFAULT_TRANSITION_SEC = 0.5
PIX_FMT = "yuv420p"
CODEC_MAP = {"h264": "libx264"}

_SILENT_AUDIO_PATH: Path | None = None


def _silent_audio() -> Path:
    """Create a 1s silent MP3 in the temp dir on first call; reuse afterwards.

    The file is reused for every silent intro/outro track in the process. ffmpeg
    will trim/loop it to the intro/outro's duration via the per-input -t flag
    when the renderer assembles the command (still scenes use -t to set length).
    """
    global _SILENT_AUDIO_PATH
    if _SILENT_AUDIO_PATH and _SILENT_AUDIO_PATH.exists():
        return _SILENT_AUDIO_PATH
    out = Path(tempfile.gettempdir()) / "obify_silent_1s.mp3"
    if not out.exists():
        _sp.run([
            "ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
            "-t", "1", "-q:a", "9", "-c:a", "libmp3lame", out.as_posix(),
        ], check=True, capture_output=True)
    _SILENT_AUDIO_PATH = out
    return out


def _pseudo_scene_from_intro_outro(io: IntroOutro, *, idx: int) -> Scene:
    """Wrap an IntroOutro as a Scene the rest of the pipeline can consume."""
    vo_path = io.voiceover_path or _silent_audio()
    return Scene(
        id=f"io-{idx}", start_sec=0.0, duration_sec=io.duration_sec,
        voiceover_path=vo_path,
        visuals=[VisualClip(visual=StillVisual(path=io.visual_path, ken_burns=None), duration_sec=None)],
        transition_in=None,
    )


def _all_scenes(scene_list: SceneList) -> list[Scene]:
    """Merge intro + scenes + outro into a single Scene list with silent VOs as needed."""
    out: list[Scene] = []
    if scene_list.intro is not None:
        out.append(_pseudo_scene_from_intro_outro(scene_list.intro, idx=0))
    out.extend(scene_list.scenes)
    if scene_list.outro is not None:
        out.append(_pseudo_scene_from_intro_outro(scene_list.outro, idx=len(out)))
    return out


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


def _video_chain(scenes: list[Scene]) -> tuple[list[str], str]:
    """Build a left-to-right video chain. Each step is concat (cut) or xfade.

    Returns (chunks, final_label).
    """
    from obify.renderers.ffmpeg.transitions import xfade_chunk

    if len(scenes) == 1:
        return ["[v0]null[vout]"], "[vout]"

    chunks: list[str] = []
    prev_label = "[v0]"
    accumulator_dur = scenes[0].duration_sec

    for i in range(1, len(scenes)):
        scene = scenes[i]
        next_input = f"[v{i}]"
        out_label = "[vout]" if i == len(scenes) - 1 else f"[vstep{i}]"
        if scene.transition_in in (None, "cut"):
            chunks.append(f"{prev_label}{next_input}concat=n=2:v=1:a=0{out_label}")
            accumulator_dur += scene.duration_sec
        else:
            tdur = DEFAULT_TRANSITION_SEC
            chunks.append(xfade_chunk(
                prev_label=prev_label, next_input_label=next_input,
                out_label=out_label, transition=scene.transition_in,
                accumulator_dur=accumulator_dur, transition_dur=tdur,
            ))
            accumulator_dur += scene.duration_sec - tdur
        prev_label = out_label

    return chunks, "[vout]"


def _audio_chain(n_scenes: int, vo_input_offset: int,
                 voiceover_gain_db: float,
                 *, final_label: str = "[aout]") -> tuple[list[str], str]:
    """Concat VO audio streams and apply optional gain. Returns chunks and final label."""
    if n_scenes == 1:
        ref = f"[{vo_input_offset}:a]"
        if voiceover_gain_db == 0.0:
            return [f"{ref}anull{final_label}"], final_label
        return [f"{ref}volume={voiceover_gain_db:g}dB{final_label}"], final_label

    refs = "".join(f"[{vo_input_offset + i}:a]" for i in range(n_scenes))
    if voiceover_gain_db == 0.0:
        return [f"{refs}concat=n={n_scenes}:v=0:a=1{final_label}"], final_label
    return [
        f"{refs}concat=n={n_scenes}:v=0:a=1[vo_concat]",
        f"[vo_concat]volume={voiceover_gain_db:g}dB{final_label}",
    ], final_label


def build_command(scene_list: SceneList, output_path: Path) -> list[str]:
    cmd: list[str] = ["ffmpeg", "-y"]
    all_scenes = _all_scenes(scene_list)
    n = len(all_scenes)

    for scene in all_scenes:
        cmd.extend(_video_input_args(scene))
    vo_offset = n
    for scene in all_scenes:
        cmd.extend(_audio_input_args(scene))

    has_music = bool(scene_list.audio.music)
    music_input_idx = None
    if has_music:
        music_input_idx = vo_offset + n
        cmd.extend(["-i", scene_list.audio.music[0].path.as_posix()])

    chunks: list[str] = []
    for i, scene in enumerate(all_scenes):
        chunks.append(_per_input_video_filter(i, scene, scene_list.output))
    v_chunks, v_label = _video_chain(all_scenes)
    chunks.extend(v_chunks)

    vo_label = "[vo_only]" if has_music else "[aout]"
    a_chunks, _ = _audio_chain(
        n, vo_offset, scene_list.audio.voiceover_gain_db,
        final_label=vo_label,
    )
    chunks.extend(a_chunks)

    if has_music:
        m = scene_list.audio.music[0]
        chunks.append(music_chunk(
            input_label=f"[{music_input_idx}:a]", out_label="[music]",
            volume_db=m.volume_db, fade_in_sec=m.fade_in_sec,
            fade_out_sec=m.fade_out_sec,
            total_duration_sec=scene_list.total_duration_sec,
        ))
        chunks.append("[vo_only][music]amix=inputs=2:duration=first:dropout_transition=0[aout]")
    a_label = "[aout]"

    cmd.extend(["-filter_complex", ";".join(chunks)])
    cmd.extend(["-map", v_label, "-map", a_label])

    try:
        codec = CODEC_MAP[scene_list.output.codec]
    except KeyError as e:
        raise NotImplementedError(
            f"FFmpegRenderer does not support codec {scene_list.output.codec!r}; "
            f"supported: {sorted(CODEC_MAP)}"
        ) from e
    cmd.extend([
        "-c:v", codec, "-pix_fmt", PIX_FMT,
        "-r", str(scene_list.output.framerate),
        "-c:a", "aac", "-b:a", "192k",
        "-t", _fmt(scene_list.total_duration_sec),
        output_path.as_posix(),
    ])
    return cmd
