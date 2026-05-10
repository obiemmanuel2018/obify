from __future__ import annotations

import subprocess as _sp
import tempfile
from dataclasses import dataclass
from pathlib import Path

from obify.core.models import IntroOutro, MotionVisual, OutputSettings, Scene, SceneList, StillVisual, VisualClip
from obify.renderers.ffmpeg.audio import music_chunk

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


def _video_input_args_for_clip(clip: VisualClip, *, duration: float) -> list[str]:
    """ffmpeg input flags for a single VisualClip's video source.

    `duration` is the effective ffmpeg input length (may exceed clip.duration_sec
    when crossfades extend the clip past its logical boundaries). For ken_burns
    stills, zoompan owns the duration via d=<frames>; for non-ken_burns stills,
    -t sets the input length explicitly.
    """
    visual = clip.visual
    if isinstance(visual, StillVisual):
        if visual.ken_burns is not None:
            return ["-i", visual.path.as_posix()]
        return ["-loop", "1", "-t", _fmt(duration),
                "-i", visual.path.as_posix()]
    if isinstance(visual, MotionVisual):
        if visual.fit == "loop":
            return ["-stream_loop", "-1", "-t", _fmt(duration),
                    "-i", visual.path.as_posix()]
        if visual.fit == "trim":
            return ["-t", _fmt(duration),
                    "-i", visual.path.as_posix()]
        if visual.fit == "stretch":
            raise NotImplementedError(
                "MotionVisual fit=stretch is not supported by FFmpegRenderer."
            )
    raise NotImplementedError(f"unknown visual: {visual!r}")


def _audio_input_args(scene: Scene) -> list[str]:
    return ["-i", scene.voiceover_path.as_posix()]


def _fmt(x: float) -> str:
    """Compact float formatting for ffmpeg args."""
    return f"{x:g}"


def _per_input_video_filter_flat(
    flat_idx: int, scene_idx: int, clip_idx: int, clip: VisualClip,
    output: OutputSettings, *, duration: float,
) -> str:
    """Normalise size/SAR/fps and apply ken-burns if a still requests it.

    `duration` is the effective ffmpeg input length — used to compute zoompan
    `d=<frames>` so the Ken Burns curve covers the full extended window
    (including any crossfade overhang on either side).

    Output label: [v_<scene_idx>_<clip_idx>]
    """
    out_label = f"[v_{scene_idx}_{clip_idx}]"
    visual = clip.visual
    # Scale-and-crop ("cover") — fills the output frame with no letterbox/pillarbox.
    # Sources whose aspect ratio doesn't match output are scaled so the smaller
    # dimension matches, then the overflow is cropped from the center. AI-generated
    # square stills (1024x1024) lose some top/bottom; portraits lose more sides.
    # If you ever want letterbox-with-black-bars instead, swap `increase`→`decrease`
    # and replace the `crop` filter with the equivalent `pad` filter.
    if isinstance(visual, StillVisual) and visual.ken_burns is not None:
        # Smooth Ken Burns chain at 1.5x working resolution:
        #   1. lanczos scale to fit inside 1.5x output canvas, pad with black.
        #   2. zoompan operates on the 2880x1620 canvas — each integer-pixel
        #      rounding step represents 2/3 of an output pixel, giving sub-
        #      pixel smoothness without zoompan needing real sub-pixel logic.
        #   3. Final lanczos scale to output. Masks zoompan's internal bilinear
        #      scaling, which is the worst quality option ffmpeg has and is
        #      otherwise responsible for the soft, jittery feel of stock
        #      zoompan output.
        # 1.5x is the memory/quality sweet spot. 2x produced beautifully smooth
        # motion but blew the filter graph budget on 60+ visual manifests.
        # 1.5x = 2.25x pixel count vs 2x's 4x, ~half the memory cost.
        from obify.renderers.ffmpeg.kenburns import kenburns_filter
        frames = max(1, int(round(duration * output.framerate)))
        upscale_w = int(output.width * 1.5)
        upscale_h = int(output.height * 1.5)
        kb = kenburns_filter(
            visual.ken_burns,
            frames=frames, width=upscale_w, height=upscale_h,
            fps=output.framerate,
        )
        fit_filter = (
            f"scale={upscale_w}:{upscale_h}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={upscale_w}:{upscale_h},"
            if visual.fit == "cover"
            else
            f"scale={upscale_w}:{upscale_h}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"pad={upscale_w}:{upscale_h}:(ow-iw)/2:(oh-ih)/2:color=black,"
        )
        return (
            f"[{flat_idx}:v]"
            f"{fit_filter}"
            f"setsar=1,"
            f"{kb},"
            f"scale={output.width}:{output.height}:flags=lanczos"
            f"{out_label}"
        )

    # Non-ken-burns: letterbox-fit ("contain"). Image is scaled to fit inside
    # the output frame preserving its aspect ratio; remaining canvas is black.
    # No cropping — the entire source image is always visible.
    if isinstance(visual, StillVisual) and visual.fit == "cover":
        base = (
            f"[{flat_idx}:v]scale={output.width}:{output.height}:force_original_aspect_ratio=increase,"
            f"crop={output.width}:{output.height},"
            f"setsar=1,fps={output.framerate}"
        )
    else:
        base = (
            f"[{flat_idx}:v]scale={output.width}:{output.height}:force_original_aspect_ratio=decrease,"
            f"pad={output.width}:{output.height}:(ow-iw)/2:(oh-ih)/2:color=black,"
            f"setsar=1,fps={output.framerate}"
        )
    return f"{base}{out_label}"


# Boundaries with effective xfade duration < this threshold fall back to a
# hard concat. Generous enough that only sub-100ms visuals trip it, which
# shouldn't exist in practice.
_XFADE_MIN_DUR_SEC = 0.05


def _clamped_xfade_durations(logical_durs: list[float], *, xfade_dur: float) -> list[float]:
    """Per-boundary effective xfade duration, with clamp + sub-threshold fallback.

    For N logical durations, returns N-1 per-boundary values. Each boundary k
    (between clips k and k+1) is clamped to `min(xfade_dur, d_k / 2, d_{k+1} / 2)`
    so neither neighbor is more than 50% covered. If the clamped value falls
    below `_XFADE_MIN_DUR_SEC`, the boundary uses concat instead — represented
    as 0.0 in the returned list.
    """
    n = len(logical_durs)
    if n < 2:
        return []
    out: list[float] = []
    for k in range(n - 1):
        left = logical_durs[k]
        right = logical_durs[k + 1]
        d = min(xfade_dur, left / 2.0, right / 2.0)
        if d < _XFADE_MIN_DUR_SEC:
            out.append(0.0)
        else:
            out.append(d)
    return out


def _effective_input_durations(
    logical_durs: list[float], *, boundary_durs: list[float]
) -> list[float]:
    """Per-clip ffmpeg input duration after extending into adjacent crossfades.

    Each clip extends by `boundary_dur / 2` into each neighboring boundary it
    has. First clip has no left neighbor; last clip has no right neighbor;
    single-clip scene returns logical durations unchanged.
    """
    n = len(logical_durs)
    if n != len(boundary_durs) + 1:
        raise ValueError(
            f"boundary_durs length must be len(logical_durs) - 1; "
            f"got {len(boundary_durs)} for {n} clips"
        )
    out: list[float] = []
    for i in range(n):
        left_ext = boundary_durs[i - 1] / 2.0 if i > 0 else 0.0
        right_ext = boundary_durs[i] / 2.0 if i < n - 1 else 0.0
        out.append(logical_durs[i] + left_ext + right_ext)
    return out


def _xfade_offsets(
    logical_durs: list[float], *, boundary_durs: list[float]
) -> list[float]:
    """Offset (in seconds) at which each xfade starts, in the chained graph.

    Returns one offset per boundary. Offset k = (sum of d_0..d_k) - D_k / 2.
    Concat boundaries (D_k == 0.0) still get an offset entry but it's unused.
    """
    n = len(logical_durs)
    if n != len(boundary_durs) + 1:
        raise ValueError(
            f"boundary_durs length must be len(logical_durs) - 1; "
            f"got {len(boundary_durs)} for {n} clips"
        )
    out: list[float] = []
    cumulative = 0.0
    for k in range(len(boundary_durs)):
        cumulative += logical_durs[k]
        out.append(cumulative - boundary_durs[k] / 2.0)
    return out


def _within_scene_xfade_chain(
    scene_idx: int, n_clips: int, framerate: int,
    *, boundary_durs: list[float], boundary_offsets: list[float],
) -> list[str]:
    """Collapse N per-clip streams into one scene stream.

    For 1 clip: pass-through normalisation (identical to the legacy single-clip
    concat-path output).

    For N>1 clips: emit N per-clip normalisation chunks, then N-1 chained
    xfade-or-concat chunks left-to-right. Each step:
      - if boundary_durs[k] > 0: xfade with duration=boundary_durs[k] and
        offset=boundary_offsets[k]
      - if boundary_durs[k] == 0: concat (sub-threshold fallback)
    Each step's output is re-normalised because both xfade and concat rebase
    to AV_TIME_BASE 1/1000000.

    boundary_durs and boundary_offsets must each have length n_clips - 1.

    `boundary_durs[k] == 0.0` is a sentinel produced by `_clamped_xfade_durations`
    when the effective xfade duration would be below `_XFADE_MIN_DUR_SEC`; this
    function detects it and uses concat instead of xfade for that boundary.
    """
    out_label = f"[v_scene_{scene_idx}]"
    norm = f"fps={framerate},format={PIX_FMT},settb=1/{framerate},setpts=PTS-STARTPTS"

    if n_clips == 1:
        return [f"[v_{scene_idx}_0]{norm}{out_label}"]

    if len(boundary_durs) != n_clips - 1 or len(boundary_offsets) != n_clips - 1:
        raise ValueError(
            f"boundary_durs/boundary_offsets length must be n_clips-1; "
            f"got {len(boundary_durs)}/{len(boundary_offsets)} for {n_clips} clips"
        )

    chunks: list[str] = []
    # 1. Per-clip normalisation — required for xfade input matching.
    norm_labels: list[str] = []
    for i in range(n_clips):
        nl = f"[v_{scene_idx}_{i}_n]"
        chunks.append(f"[v_{scene_idx}_{i}]{norm}{nl}")
        norm_labels.append(nl)

    # 2. Chained xfade-or-concat, left-to-right.
    prev_label = norm_labels[0]
    for k in range(n_clips - 1):
        next_label = norm_labels[k + 1]
        step_out = out_label if k == n_clips - 2 else f"[v_step_{scene_idx}_{k}]"
        d = boundary_durs[k]
        if d > 0.0:
            tmp = f"[xf_{scene_idx}_{k}]"
            chunks.append(
                f"{prev_label}{next_label}"
                f"xfade=transition=dissolve:duration={d:g}:offset={boundary_offsets[k]:g}"
                f"{tmp}"
            )
            chunks.append(f"{tmp}{norm}{step_out}")
        else:
            tmp = f"[cc_{scene_idx}_{k}]"
            chunks.append(f"{prev_label}{next_label}concat=n=2:v=1:a=0{tmp}")
            chunks.append(f"{tmp}{norm}{step_out}")
        prev_label = step_out

    return chunks


def _video_chain(
    scenes: list[Scene],
    framerate: int,
    *,
    transition_dur_sec: float,
    scene_labels: list[str] | None = None,
) -> tuple[list[str], str]:
    """Build a left-to-right video chain over [v_scene_*] labels.

    Each step is concat (cut) or xfade. Returns (chunks, final_label).

    Both `concat` and `xfade` rebase their output to AV_TIME_BASE (1/1000000),
    which then mismatches the next per-scene input still at 1/<framerate>.
    Append `fps,format,settb,setpts` after every step in the chain so each
    step's output goes back to the per-scene normalised form before being
    consumed by the next operation.
    """
    from obify.renderers.ffmpeg.transitions import xfade_chunk

    if len(scenes) == 1:
        first = scene_labels[0] if scene_labels else "[v_scene_0]"
        return [f"{first}null[vout]"], "[vout]"

    norm = f"fps={framerate},format={PIX_FMT},settb=1/{framerate},setpts=PTS-STARTPTS"
    chunks: list[str] = []
    labels = scene_labels or [f"[v_scene_{i}]" for i in range(len(scenes))]
    prev_label = labels[0]
    accumulator_dur = scenes[0].duration_sec

    for i in range(1, len(scenes)):
        scene = scenes[i]
        next_input = labels[i]
        out_label = "[vout]" if i == len(scenes) - 1 else f"[vstep{i}]"
        if scene.transition_in in (None, "cut"):
            chunks.append(
                f"{prev_label}{next_input}concat=n=2:v=1:a=0,{norm}{out_label}"
            )
            accumulator_dur += scene.duration_sec
        else:
            tdur = min(transition_dur_sec, accumulator_dur / 2.0, scene.duration_sec / 2.0)
            if tdur < _XFADE_MIN_DUR_SEC:
                chunks.append(
                    f"{prev_label}{next_input}concat=n=2:v=1:a=0,{norm}{out_label}"
                )
                accumulator_dur += scene.duration_sec
                prev_label = out_label
                continue
            # xfade_chunk produces "[a][b]xfade=...[label]". We need to insert
            # the normalisation between the xfade and the label, so emit into a
            # temporary label and then normalise to the real out_label.
            tmp = f"[xf_{i}]"
            chunks.append(xfade_chunk(
                prev_label=prev_label, next_input_label=next_input,
                out_label=tmp, transition=scene.transition_in,
                accumulator_dur=accumulator_dur, transition_dur=tdur,
            ))
            chunks.append(f"{tmp}{norm}{out_label}")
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


def _style_video_filter(style: str) -> str:
    if style == "cinematic":
        return "eq=contrast=1.06:saturation=1.08:brightness=-0.015,vignette=PI/5,unsharp=lx=5:ly=5:la=0.35"
    if style == "documentary":
        return "eq=contrast=1.03:saturation=0.98,unsharp=lx=5:ly=5:la=0.3"
    if style == "shorts":
        return "eq=contrast=1.08:saturation=1.12,unsharp=lx=5:ly=5:la=0.45"
    return "unsharp=lx=5:ly=5:la=0.4"


def _escape_drawtext_text(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
        .replace("\n", "\\n")
    )


def _text_position_expr(position: str, kind: str) -> tuple[str, str]:
    x = "(w-text_w)/2"
    if position == "center":
        return x, "(h-text_h)/2"
    if position == "upper":
        return x, "h*0.12"
    if kind == "caption":
        return x, "h-text_h-h*0.08"
    return x, "h*0.72"


def _text_style(output: OutputSettings, kind: str) -> tuple[int, str, str, str]:
    if kind == "title":
        return (
            max(36, int(output.height * 0.062)),
            "white",
            "black@0.55",
            f"{int(output.width * 0.10)}:y={int(output.height * 0.24)}:"
            f"w={int(output.width * 0.80)}:h={int(output.height * 0.52)}",
        )
    if kind == "label":
        return (
            max(26, int(output.height * 0.036)),
            "white",
            "black@0.45",
            f"{int(output.width * 0.08)}:y={int(output.height * 0.08)}:"
            f"w={int(output.width * 0.84)}:h={int(output.height * 0.14)}",
        )
    return (
        max(28, int(output.height * 0.044)),
        "white",
        "black@0.55",
        f"{int(output.width * 0.08)}:y={int(output.height * 0.76)}:"
        f"w={int(output.width * 0.84)}:h={int(output.height * 0.17)}",
    )


def _fontfile_option() -> str:
    font = Path("C:/Windows/Fonts/arial.ttf")
    if not font.exists():
        return ""
    return "fontfile='C\\:/Windows/Fonts/arial.ttf':"


def _scene_text_overlay_chunks(scene_idx: int, scene: Scene, output: OutputSettings) -> tuple[list[str], str]:
    """Apply scene-relative text overlays to [v_scene_N] and return final label."""
    if not scene.text_overlays:
        return [], f"[v_scene_{scene_idx}]"

    chunks: list[str] = []
    current = f"[v_scene_{scene_idx}]"
    for overlay_idx, overlay in enumerate(scene.text_overlays):
        out_label = f"[v_scene_{scene_idx}_text_{overlay_idx}]"
        end = (
            scene.duration_sec
            if overlay.duration_sec is None
            else min(scene.duration_sec, overlay.start_sec + overlay.duration_sec)
        )
        if end <= overlay.start_sec:
            continue
        font_size, font_color, box_color, box = _text_style(output, overlay.kind)
        x, y = _text_position_expr(overlay.position, overlay.kind)
        text = _escape_drawtext_text(overlay.text)
        chunks.append(
            f"{current}"
            f"drawbox=x={box}:color={box_color}:t=fill:"
            f"enable='between(t,{overlay.start_sec:g},{end:g})',"
            f"drawtext={_fontfile_option()}text='{text}':x={x}:y={y}:fontsize={font_size}:"
            f"fontcolor={font_color}:line_spacing={max(6, int(font_size * 0.18))}:"
            f"box=0:shadowcolor=black@0.8:shadowx=2:shadowy=2:"
            f"enable='between(t,{overlay.start_sec:g},{end:g})'"
            f"{out_label}"
        )
        current = out_label
    return chunks, current


@dataclass(frozen=True)
class _ResolvedScene:
    """Per-scene values computed once and reused across video-input, per-clip
    filter, and within-scene chain construction in `build_command`.
    """
    scene: Scene
    clips: list[VisualClip]
    effective: list[float]   # per-clip effective ffmpeg input duration
    boundary: list[float]    # per-boundary clamped xfade duration (0.0 = concat)
    offsets: list[float]     # per-boundary xfade offset


def build_command(scene_list: SceneList, output_path: Path) -> list[str]:
    cmd: list[str] = ["ffmpeg", "-y"]
    all_scenes = _all_scenes(scene_list)
    n = len(all_scenes)

    # --- Compute per-scene effective input durations and xfade offsets ---
    # These drive both the ffmpeg input -t flags and the within-scene xfade chain.
    resolved_scenes: list[_ResolvedScene] = []
    for scene in all_scenes:
        resolved_clips = _resolve_clip_durations(scene)
        logical = [c.duration_sec for c in resolved_clips]
        boundary = _clamped_xfade_durations(
            logical, xfade_dur=scene_list.output.transition_dur_sec
        )
        offsets = _xfade_offsets(logical, boundary_durs=boundary)
        effective = _effective_input_durations(logical, boundary_durs=boundary)
        resolved_scenes.append(_ResolvedScene(
            scene=scene, clips=resolved_clips, effective=effective,
            boundary=boundary, offsets=offsets,
        ))
        for clip, eff in zip(resolved_clips, effective):
            cmd.extend(_video_input_args_for_clip(clip, duration=eff))

    total_visual_inputs = sum(len(rs.clips) for rs in resolved_scenes)
    vo_offset = total_visual_inputs

    for scene in all_scenes:
        cmd.extend(_audio_input_args(scene))

    music_cues = scene_list.audio.music
    n_music = len(music_cues)
    music_input_indices: list[int] = []
    for cue in music_cues:
        music_input_indices.append(vo_offset + n + len(music_input_indices))
        cmd.extend(["-i", cue.path.as_posix()])

    chunks: list[str] = []

    # 1. Per-clip video filters (use EFFECTIVE durations so zoompan covers the full window)
    flat_idx = 0
    for scene_idx, rs in enumerate(resolved_scenes):
        for clip_idx, (clip, eff) in enumerate(zip(rs.clips, rs.effective)):
            chunks.append(
                _per_input_video_filter_flat(
                    flat_idx, scene_idx, clip_idx, clip, scene_list.output,
                    duration=eff,
                )
            )
            flat_idx += 1

    # 2. Within-scene chains (xfade between visuals; concat fallback for sub-threshold boundaries)
    for scene_idx, rs in enumerate(resolved_scenes):
        chunks.extend(_within_scene_xfade_chain(
            scene_idx, len(rs.clips), scene_list.output.framerate,
            boundary_durs=rs.boundary, boundary_offsets=rs.offsets,
        ))

    scene_video_labels: list[str] = []
    for scene_idx, scene in enumerate(all_scenes):
        overlay_chunks, final_label = _scene_text_overlay_chunks(
            scene_idx, scene, scene_list.output
        )
        chunks.extend(overlay_chunks)
        scene_video_labels.append(final_label)

    # 3. Inter-scene chain (operates on [v_scene_*] labels)
    v_chunks, v_label = _video_chain(
        all_scenes,
        scene_list.output.framerate,
        transition_dur_sec=scene_list.output.transition_dur_sec,
        scene_labels=scene_video_labels,
    )
    chunks.extend(v_chunks)

    vo_label = "[vo_only]" if n_music > 0 else "[aout]"
    a_chunks, _ = _audio_chain(
        n, vo_offset, scene_list.audio.voiceover_gain_db,
        final_label=vo_label,
    )
    chunks.extend(a_chunks)

    if n_music > 0:
        music_labels: list[str] = []
        for i, cue in enumerate(music_cues):
            cue_input_idx = music_input_indices[i]
            cue_label = f"[m_{i}]"
            cue_total = cue.duration_sec if cue.duration_sec is not None else (
                scene_list.total_duration_sec - cue.start_sec
            )
            chunks.append(music_chunk(
                input_label=f"[{cue_input_idx}:a]",
                out_label=cue_label,
                volume_db=cue.volume_db,
                fade_in_sec=cue.fade_in_sec,
                fade_out_sec=cue.fade_out_sec,
                total_duration_sec=cue_total,
                start_sec=cue.start_sec,
            ))
            music_labels.append(cue_label)

        if n_music == 1:
            music_bus = music_labels[0]
        else:
            # Mix all cues into a single [music_pre_duck] bus
            mix_inputs = "".join(music_labels)
            chunks.append(
                f"{mix_inputs}amix=inputs={n_music}:duration=longest:dropout_transition=0[music_pre_duck]"
            )
            music_bus = "[music_pre_duck]"

        # Auto-duck music under VO using sidechaincompress. Whenever the VO
        # bus exceeds threshold, the music bus is attenuated by ratio. Use a
        # split of [vo_only] so the original VO can also be mixed straight in
        # (sidechain consumes one copy as the trigger). Settings are the
        # documentary-podcast standard (threshold -32dB, ratio 8:1, fast
        # attack, slow release for natural recovery).
        chunks.append("[vo_only]asplit=2[vo_mix][vo_key]")
        chunks.append(
            f"{music_bus}[vo_key]sidechaincompress="
            f"threshold=0.04:ratio=8:attack=20:release=400:makeup=1[music_ducked]"
        )
        chunks.append(
            "[vo_mix][music_ducked]amix=inputs=2:duration=first:dropout_transition=0[aout]"
        )
    a_label = "[aout]"

    # Master polish before mapping:
    #   • subtle unsharp on the final video to compensate lanczos softness
    #     (lx/ly = 5 is the kernel radius, la = 0.4 is a gentle amount)
    #   • master audio fade-in 1s and fade-out 2s for clean start/end
    total = scene_list.total_duration_sec
    chunks.append(f"{v_label}{_style_video_filter(scene_list.output.style)}[vout_master]")
    fade_out_st = max(0.0, total - 2.0)
    chunks.append(
        f"{a_label}afade=t=in:st=0:d=1,afade=t=out:st={fade_out_st:g}:d=2[aout_master]"
    )
    v_label = "[vout_master]"
    a_label = "[aout_master]"

    cmd.extend(["-filter_complex", ";".join(chunks)])
    cmd.extend(["-map", v_label, "-map", a_label])

    try:
        codec = CODEC_MAP[scene_list.output.codec]
    except KeyError as e:
        raise NotImplementedError(
            f"FFmpegRenderer does not support codec {scene_list.output.codec!r}; "
            f"supported: {sorted(CODEC_MAP)}"
        ) from e
    # Premium x264 settings: preset=slow trades encode time for ~30% smaller
    # files at the same quality. CRF 18 is "visually lossless" (broadcast/master
    # tier). Audio AAC at 192 kb/s is YouTube's recommended ceiling.
    cmd.extend([
        "-c:v", codec, "-preset", "slow", "-crf", "18", "-pix_fmt", PIX_FMT,
        "-r", str(scene_list.output.framerate),
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        "-t", _fmt(total),
        output_path.as_posix(),
    ])
    return cmd


def _resolve_clip_durations(scene: Scene) -> list[VisualClip]:
    """Return clips with all duration_sec values filled in (no None).

    Rules:
    - If there is exactly one clip with duration_sec=None, it gets the full scene duration.
    - If multiple clips exist, explicit durations are subtracted and the remainder
      goes to the single implicit-duration clip (if any).
    - If all clips have explicit durations, they are used as-is.
    """
    clips = scene.visuals
    explicit_total = sum(c.duration_sec for c in clips if c.duration_sec is not None)
    implicit_clips = [c for c in clips if c.duration_sec is None]

    if not implicit_clips:
        # All explicit — use as-is
        return list(clips)

    if len(implicit_clips) > 1:
        # Multiple implicit clips: distribute remainder equally
        remainder = max(0.0, scene.duration_sec - explicit_total)
        per_implicit = remainder / len(implicit_clips)
        result: list[VisualClip] = []
        for c in clips:
            if c.duration_sec is None:
                result.append(VisualClip(visual=c.visual, duration_sec=per_implicit))
            else:
                result.append(c)
        return result

    # Exactly one implicit clip gets the remainder
    remainder = max(0.0, scene.duration_sec - explicit_total)
    result = []
    for c in clips:
        if c.duration_sec is None:
            result.append(VisualClip(visual=c.visual, duration_sec=remainder))
        else:
            result.append(c)
    return result
