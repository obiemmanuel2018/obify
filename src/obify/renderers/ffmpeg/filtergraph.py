from __future__ import annotations

import subprocess as _sp
import tempfile
from dataclasses import dataclass
from pathlib import Path

from obify.core.models import (
    AudioMixSettings, IntroOutro, MotionVisual, OutputSettings, Scene, SceneList, StillVisual,
    VideoVisual, VisualClip, VoiceoverCleanupSettings,
)
from obify.core.timeline import EditTimeline, TimelineClip, TimelineTransition
from obify.core.timeline_compiler import (
    apply_boundary_transition_styles as _timeline_apply_boundary_transition_styles,
    clamped_xfade_durations as _timeline_clamped_xfade_durations,
    effective_input_durations as _timeline_effective_input_durations,
    inter_scene_transition_decision as _timeline_inter_scene_transition_decision,
    timeline_from_scene_list,
    visual_boundary_transition as _timeline_visual_boundary_transition,
    within_scene_boundary_transition_types as _timeline_within_scene_boundary_transition_types,
    xfade_offsets as _timeline_xfade_offsets,
)
from obify.renderers.ffmpeg.audio import music_chunk, voiceover_cleanup_filter

PIX_FMT = "yuv420p"
CODEC_MAP = {"h264": "libx264"}
CHUNKED_RENDER_VISUAL_INPUTS = 40
PREMIUM_CHUNKED_RENDER_VISUAL_INPUTS = 6

_SILENT_AUDIO_PATH: Path | None = None


@dataclass(frozen=True)
class _TimelineAudioCue:
    path: Path
    mix: AudioMixSettings
    start_sec: float
    duration_sec: float
    loop: bool = False
    source_offset_sec: float = 0.0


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
        if _clip_ken_burns(clip) is not None:
            return ["-i", visual.path.as_posix()]
        return ["-loop", "1", "-t", _fmt(duration),
                "-i", visual.path.as_posix()]
    if isinstance(visual, (MotionVisual, VideoVisual)):
        if visual.fit == "loop":
            return ["-stream_loop", "-1", "-t", _fmt(duration),
                    "-i", visual.path.as_posix()]
        if visual.fit == "trim":
            return ["-t", _fmt(duration),
                    "-i", visual.path.as_posix()]
        if visual.fit == "stretch":
            raise NotImplementedError(
                f"{type(visual).__name__} fit=stretch is not supported by FFmpegRenderer."
            )
    raise NotImplementedError(f"unknown visual: {visual!r}")


def _audio_input_args(scene: Scene) -> list[str]:
    return ["-i", (scene.voiceover_path or _silent_audio()).as_posix()]


def _music_input_args(cue) -> list[str]:
    args: list[str] = []
    if cue.loop:
        args.extend(["-stream_loop", "-1"])
    args.extend(["-i", cue.path.as_posix()])
    return args


def _fmt(x: float) -> str:
    """Compact float formatting for ffmpeg args."""
    return f"{x:g}"


def _ken_burns_scale(output: OutputSettings) -> float:
    if output.ken_burns_quality == "premium":
        return 2.5
    return 1.75


def _clip_ken_burns(clip: VisualClip, *, scene_idx: int = 0, clip_idx: int = 0) -> str | None:
    visual = clip.visual
    if not isinstance(visual, StillVisual):
        return None
    if visual.ken_burns is not None:
        return visual.ken_burns
    if clip.shot_type == "final_hold":
        return "hold"
    camera = clip.camera
    if camera is None:
        return None
    if camera.move == "locked":
        return "hold"
    if camera.move == "pull_back":
        return {
            "subtle": "subtle_zoom_out",
            "normal": "slow_zoom_out",
            "dramatic": "dramatic_zoom_out",
        }[camera.intensity]
    if camera.move == "pan":
        if camera.anchor == "horizon":
            return {
                "subtle": "subtle_pan_down",
                "normal": "pan_down",
                "dramatic": "dramatic_pan_down",
            }[camera.intensity]
        if camera.anchor == "face_left_third":
            return "subtle_pan_left" if camera.intensity == "subtle" else "pan_left"
        if camera.anchor == "object_right":
            return "subtle_pan_right" if camera.intensity == "subtle" else "pan_right"
        if (scene_idx + clip_idx) % 2:
            return "subtle_pan_left" if camera.intensity == "subtle" else "pan_left"
        return {
            "subtle": "subtle_pan_right",
            "normal": "pan_right",
            "dramatic": "dramatic_pan_right",
        }[camera.intensity]
    if camera.move == "drift":
        if camera.anchor == "horizon":
            return {
                "subtle": "subtle_pan_down",
                "normal": "pan_down",
                "dramatic": "dramatic_pan_down",
            }[camera.intensity]
        if camera.anchor == "object_right":
            return "subtle_pan_right" if camera.intensity == "subtle" else "pan_right"
        if (scene_idx + clip_idx) % 2:
            return "subtle_pan_right" if camera.intensity == "subtle" else "pan_right"
        return "subtle_pan_left" if camera.intensity == "subtle" else "pan_left"
    if camera.move == "settle":
        return "pan_left_settle" if camera.anchor == "horizon" else "zoom_in_hold"
    if camera.move == "orbit":
        return "pan_up_left" if (scene_idx + clip_idx) % 2 else "pan_down_right"
    if camera.move == "dolly_zoom":
        return "zoom_in_hold"
    if camera.move == "rack_focus":
        return "hold"
    return {
        "subtle": "subtle_zoom_in",
        "normal": "slow_zoom_in",
        "dramatic": "dramatic_zoom_in",
    }[camera.intensity]


def _grade_video_filter(grade) -> str:
    if grade is None:
        return ""
    contrast = {"soft": 0.96, "normal": 1.0, "strong": 1.08}[grade.contrast]
    saturation = {"restrained": 0.88, "normal": 1.0, "rich": 1.12}[grade.saturation]
    brightness = {"cool": -0.01, "neutral": 0.0, "warm": 0.01}[grade.temperature]
    filters = [f"eq=contrast={contrast:g}:saturation={saturation:g}:brightness={brightness:g}"]
    if grade.temperature == "warm":
        filters.append("colorbalance=rs=0.04:gs=0.01:bs=-0.03")
    elif grade.temperature == "cool":
        filters.append("colorbalance=rs=-0.03:gs=0.0:bs=0.04")
    if grade.vignette == "subtle":
        filters.append("vignette=PI/7")
    elif grade.vignette == "strong":
        filters.append("vignette=PI/4")
    if grade.grain == "fine":
        filters.append("noise=alls=4:allf=t")
    elif grade.grain == "visible":
        filters.append("noise=alls=8:allf=t")
    return ",".join(filters)


def _append_optional_filter(chain: str, filter_text: str) -> str:
    return f"{chain},{filter_text}" if filter_text else chain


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
    ken_burns = _clip_ken_burns(clip, scene_idx=scene_idx, clip_idx=clip_idx)
    grade_filter = _grade_video_filter(clip.grade)
    motion_duration_filter = ""
    if isinstance(visual, (MotionVisual, VideoVisual)) and visual.fit == "trim":
        # A finite motion source may be shorter than its effective crossfade
        # window. Hold its final frame so anchor-timed transitions do not drift.
        motion_duration_filter = (
            f"tpad=stop_mode=clone:stop_duration={_fmt(duration)},"
            f"trim=duration={_fmt(duration)},"
        )
    # Scale-and-crop ("cover") — fills the output frame with no letterbox/pillarbox.
    # Sources whose aspect ratio doesn't match output are scaled so the smaller
    # dimension matches, then the overflow is cropped from the center. AI-generated
    # square stills (1024x1024) lose some top/bottom; portraits lose more sides.
    # If you ever want letterbox-with-black-bars instead, swap `increase`→`decrease`
    # and replace the `crop` filter with the equivalent `pad` filter.
    if isinstance(visual, StillVisual) and ken_burns is not None:
        # Smooth Ken Burns chain at an oversized working resolution:
        #   1. lanczos scale to fit inside the larger output canvas.
        #   2. zoompan operates on that larger canvas, so each integer-pixel
        #      rounding step maps to less than one output pixel, giving sub-
        #      pixel smoothness without zoompan needing real sub-pixel logic.
        #   3. Final lanczos scale to output. Masks zoompan's internal bilinear
        #      scaling, which is the worst quality option ffmpeg has and is
        #      otherwise responsible for the soft, jittery feel of stock
        #      zoompan output.
        # Premium renders chunk earlier, allowing a larger working canvas while
        # keeping long Windows ffmpeg graphs within a safer memory budget.
        from obify.renderers.ffmpeg.kenburns import kenburns_filter
        frames = max(1, int(round(duration * output.framerate)))
        scale = _ken_burns_scale(output)
        upscale_w = int(output.width * scale)
        upscale_h = int(output.height * scale)
        kb = kenburns_filter(
            ken_burns,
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
        chain = (
            f"[{flat_idx}:v]"
            f"{fit_filter}"
            f"setsar=1,"
            f"{kb},"
            f"scale={output.width}:{output.height}:flags=lanczos"
        )
        return f"{_append_optional_filter(chain, grade_filter)}{out_label}"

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
            f"[{flat_idx}:v]{motion_duration_filter}"
            f"scale={output.width}:{output.height}:force_original_aspect_ratio=decrease,"
            f"pad={output.width}:{output.height}:(ow-iw)/2:(oh-ih)/2:color=black,"
            f"setsar=1,fps={output.framerate}"
        )
    return f"{_append_optional_filter(base, grade_filter)}{out_label}"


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
    return _timeline_clamped_xfade_durations(logical_durs, xfade_dur=xfade_dur)


def _effective_input_durations(
    logical_durs: list[float], *, boundary_durs: list[float]
) -> list[float]:
    """Per-clip ffmpeg input duration after extending into adjacent crossfades.

    Each clip extends by `boundary_dur / 2` into each neighboring boundary it
    has. First clip has no left neighbor; last clip has no right neighbor;
    single-clip scene returns logical durations unchanged.
    """
    return _timeline_effective_input_durations(logical_durs, boundary_durs=boundary_durs)


def _within_scene_boundary_transitions(clips: list[VisualClip]) -> list[str]:
    return _timeline_within_scene_boundary_transition_types(clips)


def _visual_boundary_transition(left: VisualClip, right: VisualClip) -> str:
    return _timeline_visual_boundary_transition(left, right)


def _apply_boundary_transition_styles(
    boundary_durs: list[float], boundary_transitions: list[str],
) -> list[float]:
    return _timeline_apply_boundary_transition_styles(boundary_durs, boundary_transitions)


def _xfade_offsets(
    logical_durs: list[float], *, boundary_durs: list[float]
) -> list[float]:
    """Offset (in seconds) at which each xfade starts, in the chained graph.

    Returns one offset per boundary. Offset k = (sum of d_0..d_k) - D_k / 2.
    Concat boundaries (D_k == 0.0) still get an offset entry but it's unused.
    """
    return _timeline_xfade_offsets(logical_durs, boundary_durs=boundary_durs)


def _within_scene_xfade_chain(
    scene_idx: int, n_clips: int, framerate: int,
    *, boundary_durs: list[float], boundary_offsets: list[float],
    boundary_transitions: list[str] | None = None,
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
    transitions = boundary_transitions or ["dissolve"] * (n_clips - 1)
    if len(transitions) != n_clips - 1:
        raise ValueError(
            f"boundary_transitions length must be n_clips-1; "
            f"got {len(transitions)} for {n_clips} clips"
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
                f"xfade=transition={_ffmpeg_xfade_transition(transitions[k])}:"
                f"duration={d:g}:offset={boundary_offsets[k]:g}"
                f"{tmp}"
            )
            chunks.append(f"{tmp}{norm}{step_out}")
        else:
            tmp = f"[cc_{scene_idx}_{k}]"
            chunks.append(f"{prev_label}{next_label}concat=n=2:v=1:a=0{tmp}")
            chunks.append(f"{tmp}{norm}{step_out}")
        prev_label = step_out

    return chunks


def _ffmpeg_xfade_transition(transition: str) -> str:
    from obify.renderers.ffmpeg.transitions import ffmpeg_xfade_transition
    return ffmpeg_xfade_transition(transition)


def _video_chain(
    scenes: list[Scene],
    framerate: int,
    *,
    transition_dur_sec: float,
    scene_labels: list[str] | None = None,
    inter_scene_transitions: dict[str, TimelineTransition] | None = None,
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
        timeline_transition = (
            inter_scene_transitions.get(scene.id)
            if inter_scene_transitions is not None else None
        )
        if timeline_transition is not None:
            transition_type = timeline_transition.type
            tdur = timeline_transition.duration_sec
        elif scene.transition_in in (None, "cut"):
            chunks.append(
                f"{prev_label}{next_input}concat=n=2:v=1:a=0,{norm}{out_label}"
            )
            accumulator_dur += scene.duration_sec
            prev_label = out_label
            continue
        else:
            transition_type, tdur, _ = _timeline_inter_scene_transition_decision(
                scene.transition_in,
                previous_duration_sec=accumulator_dur,
                scene_duration_sec=scene.duration_sec,
                default_duration_sec=transition_dur_sec,
            )
        if transition_type == "cut" or tdur <= 0.0:
            chunks.append(
                f"{prev_label}{next_input}concat=n=2:v=1:a=0,{norm}{out_label}"
            )
            accumulator_dur += scene.duration_sec
            prev_label = out_label
            continue
        # Preserve the logical scene timeline. A plain xfade shortens the
        # output by the transition duration; pad the accumulated stream with
        # its final frame, then start the transition at the original scene
        # boundary so video length still matches the voiceover timeline.
        padded_prev = f"[vpad_{i}]"
        chunks.append(
            f"{prev_label}tpad=stop_mode=clone:stop_duration={tdur:g}"
            f"{padded_prev}"
        )
        # xfade_chunk produces "[a][b]xfade=...[label]". We need to insert
        # the normalisation between the xfade and the label, so emit into a
        # temporary label and then normalise to the real out_label.
        tmp = f"[xf_{i}]"
        chunks.append(xfade_chunk(
            prev_label=padded_prev, next_input_label=next_input,
            out_label=tmp, transition=transition_type,
            accumulator_dur=accumulator_dur + tdur, transition_dur=tdur,
        ))
        chunks.append(f"{tmp}{norm}{out_label}")
        accumulator_dur += scene.duration_sec
        prev_label = out_label

    return chunks, "[vout]"


def _audio_chain(n_scenes: int, vo_input_offset: int,
                 voiceover_gain_db: float,
                 voiceover_cleanup: VoiceoverCleanupSettings | None = None,
                 *, final_label: str = "[aout]") -> tuple[list[str], str]:
    """Concat VO audio streams and apply optional gain. Returns chunks and final label."""
    cleanup = voiceover_cleanup or VoiceoverCleanupSettings()
    chunks: list[str] = []
    refs = [f"[{vo_input_offset + i}:a]" for i in range(n_scenes)]
    if cleanup.enabled:
        cleanup_filter = voiceover_cleanup_filter(
            highpass_hz=cleanup.highpass_hz,
            noise_floor_db=cleanup.noise_floor_db,
        )
        cleaned_refs = []
        for i, ref in enumerate(refs):
            label = f"[vo_clean_{i}]"
            chunks.append(f"{ref}{cleanup_filter}{label}")
            cleaned_refs.append(label)
        refs = cleaned_refs

    if n_scenes == 1:
        ref = refs[0]
        if voiceover_gain_db == 0.0:
            chunks.append(f"{ref}anull{final_label}")
            return chunks, final_label
        chunks.append(f"{ref}volume={voiceover_gain_db:g}dB{final_label}")
        return chunks, final_label

    concat_refs = "".join(refs)
    if voiceover_gain_db == 0.0:
        chunks.append(f"{concat_refs}concat=n={n_scenes}:v=0:a=1{final_label}")
        return chunks, final_label
    chunks.extend([
        f"{concat_refs}concat=n={n_scenes}:v=0:a=1[vo_concat]",
        f"[vo_concat]volume={voiceover_gain_db:g}dB{final_label}",
    ])
    return chunks, final_label


def _music_playback_duration(cue, total_duration_sec: float) -> float:
    return min(cue.duration_sec, max(0.0, total_duration_sec - cue.start_sec))


def _voiceover_windows(scenes: list[Scene]) -> list[tuple[float, float]]:
    windows: list[tuple[float, float]] = []
    for scene in scenes:
        if scene.id.startswith("io-") or scene.voiceover_path is None:
            continue
        windows.append((scene.start_sec, scene.start_sec + scene.duration_sec))
    return windows


def _timeline_music_cues(timeline: EditTimeline) -> list[_TimelineAudioCue]:
    cues: list[_TimelineAudioCue] = []
    for track in timeline.audio_tracks:
        for clip in track.clips:
            if clip.kind not in {"music", "sfx", "ambience"} or clip.source_path is None:
                continue
            cues.append(_timeline_audio_cue_from_clip(clip))
    return sorted(cues, key=lambda cue: (cue.start_sec, cue.path.as_posix()))


def _timeline_audio_cue_from_clip(clip: TimelineClip) -> _TimelineAudioCue:
    mix_payload = clip.metadata.get("mix")
    if isinstance(mix_payload, dict):
        mix = AudioMixSettings(**mix_payload)
    else:
        mix = AudioMixSettings(role=clip.role or clip.kind, base_gain_db=0.0)
    return _TimelineAudioCue(
        path=clip.source_path,
        mix=mix,
        start_sec=clip.start_sec,
        duration_sec=clip.duration_sec,
        loop=bool(clip.metadata.get("loop", False)),
        source_offset_sec=float(clip.metadata.get("source_offset_sec", 0.0)),
    )


def _timeline_inter_scene_transitions(
    timeline: EditTimeline,
) -> dict[str, TimelineTransition]:
    return {
        transition.scene_id: transition
        for transition in timeline.transitions
        if transition.scene_id is not None and transition.id.endswith("_transition_in")
    }


def should_render_chunked(scene_list: SceneList) -> bool:
    visual_inputs = sum(len(scene.visuals) for scene in _all_scenes(scene_list))
    threshold = (
        PREMIUM_CHUNKED_RENDER_VISUAL_INPUTS
        if scene_list.output.ken_burns_quality == "premium"
        else CHUNKED_RENDER_VISUAL_INPUTS
    )
    return visual_inputs >= threshold


def _x264_output_args(
    output: OutputSettings,
    output_path: Path,
    *,
    duration_sec: float,
    crf: str | None = None,
    audio: bool = True,
    low_memory: bool = False,
) -> list[str]:
    try:
        codec = CODEC_MAP[output.codec]
    except KeyError as e:
        raise NotImplementedError(
            f"FFmpegRenderer does not support codec {output.codec!r}; "
            f"supported: {sorted(CODEC_MAP)}"
        ) from e
    if low_memory:
        # Intermediate scene chunks are re-encoded in the final stitch. Keep
        # their encoder footprint small so chunked rendering can recover from
        # Windows/x264 allocation failures caused by large filter graphs.
        # FFmpeg's native MPEG-4 encoder is less compact but needs much less
        # working memory than x264, and these files are temporary.
        args = [
            "-c:v", "mpeg4",
            "-q:v", "2",
        ]
        selected_crf = None
        audio_bitrate = "192k"
    else:
        profile = _render_profile(output)
        selected_crf = crf if crf is not None else (
            None if profile.min_video_bitrate is not None else profile.crf
        )
        audio_bitrate = profile.audio_bitrate
        args = ["-c:v", codec]
        args.extend([
            "-preset", profile.preset,
            "-profile:v", "high",
            "-level", _h264_level(output),
            "-x264-params", profile.x264_params,
        ])
        if profile.min_video_bitrate is not None:
            args.extend(["-b:v", profile.min_video_bitrate])
    if selected_crf is not None:
        args.extend(["-crf", selected_crf])
    args.extend(["-pix_fmt", PIX_FMT, "-r", str(output.framerate)])
    if audio:
        args.extend(["-c:a", "aac", "-b:a", audio_bitrate])
    else:
        args.append("-an")
    if output_path.suffix.lower() in {".mp4", ".m4v", ".mov"}:
        args.extend(["-movflags", "+faststart"])
    args.extend(["-t", _fmt(duration_sec), output_path.as_posix()])
    return args


def _h264_level(output: OutputSettings) -> str:
    pixels = output.width * output.height
    if pixels >= 3840 * 2160:
        return "5.1"
    if pixels >= 2560 * 1440:
        return "5.0"
    if output.framerate > 30:
        return "4.2"
    return "4.1"


def _style_video_filter(style: str) -> str:
    if style == "cinematic":
        return "eq=contrast=1.08:saturation=1.07:brightness=-0.012,vignette=PI/5,unsharp=lx=5:ly=5:la=0.36"
    if style == "documentary":
        return "eq=contrast=1.035:saturation=0.98:brightness=0.002,unsharp=lx=5:ly=5:la=0.28"
    if style == "shorts":
        return "eq=contrast=1.1:saturation=1.14:brightness=0.005,unsharp=lx=5:ly=5:la=0.46"
    return "eq=contrast=1.02:saturation=1.02,unsharp=lx=5:ly=5:la=0.34"


def _master_video_filter(style: str, *, total_duration_sec: float) -> str:
    fade_in = min(0.25, max(0.0, total_duration_sec / 4.0))
    fade_out = min(0.5, max(0.0, total_duration_sec / 4.0))
    fade_out_start = max(0.0, total_duration_sec - fade_out)
    filters = [_style_video_filter(style)]
    if fade_in > 0:
        filters.append(f"fade=t=in:st=0:d={fade_in:g}")
    if fade_out > 0:
        filters.append(f"fade=t=out:st={fade_out_start:g}:d={fade_out:g}")
    return ",".join(filters)


def _master_audio_filter(*, total_duration_sec: float) -> str:
    fade_out_st = max(0.0, total_duration_sec - 2.0)
    return (
        f"afade=t=in:st=0:d=1,"
        f"afade=t=out:st={fade_out_st:g}:d=2,"
        "highpass=f=35,"
        "acompressor=threshold=0.125:ratio=2:attack=20:release=250:makeup=1,"
        "loudnorm=I=-16:TP=-1.5:LRA=11:linear=false,"
        "alimiter=limit=0.89:level=disabled"
    )


def _escape_drawtext_text(text: str) -> str:
    """Escape user text for inclusion inside ffmpeg's `text='...'` argument.

    The apostrophe uses the close-escape-reopen pattern `'\\''` rather than
    the legacy `\\'`. Newer libavfilter (11.x, 2026+ builds) treats `\\'`
    inside a single-quoted arg as a string terminator instead of a literal
    apostrophe, which causes the rest of the value to be mis-parsed as
    further filter syntax and produces `No such filter: '<garbage>'`.
    `'\\''` works on both the new and old parsers.
    """
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "'\\''")
        .replace("%", "\\%")
        .replace("\n", "\\n")
    )


def _text_position_expr(position: str, kind: str) -> tuple[str, str]:
    x = "(w-text_w)/2"
    if position == "center":
        return x, "(h-text_h)/2"
    if position == "upper":
        return x, "h*0.16" if kind == "caption" else "h*0.12"
    if kind == "caption":
        return x, "h-text_h-h*0.18"
    return x, "h*0.72"


def _text_style(output: OutputSettings, kind: str) -> tuple[int, str]:
    if kind == "title":
        return (
            max(36, int(output.height * 0.062)),
            "white",
        )
    if kind == "label":
        return (
            max(26, int(output.height * 0.036)),
            "white",
        )
    return (
        max(28, int(output.height * 0.044)),
        "white",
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
        font_size, font_color = _text_style(output, overlay.kind)
        x, y = _text_position_expr(overlay.position, overlay.kind)
        text = _escape_drawtext_text(overlay.text)
        if overlay.kind == "caption":
            chunks.append(
                f"{current}"
                f"drawtext={_fontfile_option()}text='{text}':x={x}:y={y}:fontsize={font_size}:"
                f"fontcolor={font_color}:line_spacing={max(6, int(font_size * 0.18))}:"
                f"enable='between(t,{overlay.start_sec:g},{end:g})'"
                f"{out_label}"
            )
        else:
            chunks.append(
                f"{current}"
                f"drawtext={_fontfile_option()}text='{text}':x={x}:y={y}:fontsize={font_size}:"
                f"fontcolor={font_color}:line_spacing={max(6, int(font_size * 0.18))}:"
                f"box=0:borderw={max(2, int(font_size * 0.05))}:bordercolor=black@0.75:"
                f"shadowcolor=black@0.8:shadowx=2:shadowy=2:"
                f"enable='between(t,{overlay.start_sec:g},{end:g})'"
                f"{out_label}"
            )
        current = out_label
    return chunks, current


def build_scene_video_command(scene: Scene, output: OutputSettings, output_path: Path) -> list[str]:
    """Render one scene's video only.

    Chunked rendering uses this to keep each Ken Burns/xfade graph small while
    preserving the same high-quality Ken Burns path. Audio and global music are
    assembled in the final stitch command.
    """
    cmd: list[str] = ["ffmpeg", "-y"]
    resolved_clips = _resolve_clip_durations(scene)
    logical = [c.duration_sec for c in resolved_clips]
    boundary_transitions = _within_scene_boundary_transitions(resolved_clips)
    boundary = _clamped_xfade_durations(logical, xfade_dur=output.transition_dur_sec)
    boundary = _apply_boundary_transition_styles(boundary, boundary_transitions)
    offsets = _xfade_offsets(logical, boundary_durs=boundary)
    effective = _effective_input_durations(logical, boundary_durs=boundary)

    for clip, eff in zip(resolved_clips, effective):
        cmd.extend(_video_input_args_for_clip(clip, duration=eff))

    chunks: list[str] = []
    for clip_idx, (clip, eff) in enumerate(zip(resolved_clips, effective)):
        chunks.append(
            _per_input_video_filter_flat(
                clip_idx, 0, clip_idx, clip, output, duration=eff,
            )
        )
    chunks.extend(_within_scene_xfade_chain(
        0, len(resolved_clips), output.framerate,
        boundary_durs=boundary, boundary_offsets=offsets,
        boundary_transitions=boundary_transitions,
    ))
    overlay_chunks, final_label = _scene_text_overlay_chunks(0, scene, output)
    chunks.extend(overlay_chunks)

    cmd.extend(["-filter_complex_threads", "1", "-filter_complex", ";".join(chunks)])
    cmd.extend(["-map", final_label])
    cmd.extend(_x264_output_args(
        output, output_path, duration_sec=scene.duration_sec, crf="16", audio=False,
        low_memory=True,
    ))
    return cmd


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
    transitions: list[str]   # per-boundary transition grammar


@dataclass(frozen=True)
class _RenderProfile:
    preset: str
    crf: str
    audio_bitrate: str
    x264_params: str
    min_video_bitrate: str | None = None


_RENDER_PROFILES: dict[str, _RenderProfile] = {
    "draft": _RenderProfile(
        preset="veryfast",
        crf="23",
        audio_bitrate="160k",
        x264_params="keyint=90:min-keyint=30:scenecut=40",
    ),
    "balanced": _RenderProfile(
        preset="medium",
        crf="20",
        audio_bitrate="192k",
        x264_params="keyint=90:min-keyint=30:scenecut=40",
    ),
    "premium": _RenderProfile(
        preset="slow",
        crf="18",
        audio_bitrate="192k",
        x264_params="keyint=90:min-keyint=30:scenecut=40",
        min_video_bitrate="3500k",
    ),
    "master": _RenderProfile(
        preset="slower",
        crf="16",
        audio_bitrate="256k",
        x264_params="keyint=90:min-keyint=30:scenecut=40",
        min_video_bitrate="5000k",
    ),
}


def _render_profile(output: OutputSettings) -> _RenderProfile:
    return _RENDER_PROFILES.get(output.render_quality, _RENDER_PROFILES["premium"])


def build_command(
    scene_list: SceneList,
    output_path: Path,
    *,
    timeline: EditTimeline | None = None,
) -> list[str]:
    cmd: list[str] = ["ffmpeg", "-y"]
    timeline = timeline or timeline_from_scene_list(scene_list)
    all_scenes = _all_scenes(scene_list)
    n = len(all_scenes)

    # --- Compute per-scene effective input durations and xfade offsets ---
    # These drive both the ffmpeg input -t flags and the within-scene xfade chain.
    resolved_scenes: list[_ResolvedScene] = []
    for scene in all_scenes:
        resolved_clips = _resolve_clip_durations(scene)
        logical = [c.duration_sec for c in resolved_clips]
        boundary_transitions = _within_scene_boundary_transitions(resolved_clips)
        boundary = _clamped_xfade_durations(
            logical, xfade_dur=scene_list.output.transition_dur_sec
        )
        boundary = _apply_boundary_transition_styles(boundary, boundary_transitions)
        offsets = _xfade_offsets(logical, boundary_durs=boundary)
        effective = _effective_input_durations(logical, boundary_durs=boundary)
        resolved_scenes.append(_ResolvedScene(
            scene=scene, clips=resolved_clips, effective=effective,
            boundary=boundary, offsets=offsets, transitions=boundary_transitions,
        ))
        for clip, eff in zip(resolved_clips, effective):
            cmd.extend(_video_input_args_for_clip(clip, duration=eff))

    total_visual_inputs = sum(len(rs.clips) for rs in resolved_scenes)
    vo_offset = total_visual_inputs

    for scene in all_scenes:
        cmd.extend(_audio_input_args(scene))

    music_cues = _timeline_music_cues(timeline)
    n_music = len(music_cues)
    voiceover_windows = _voiceover_windows(all_scenes)
    music_input_indices: list[int] = []
    for cue in music_cues:
        music_input_indices.append(vo_offset + n + len(music_input_indices))
        cmd.extend(_music_input_args(cue))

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
            boundary_transitions=rs.transitions,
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
        inter_scene_transitions=_timeline_inter_scene_transitions(timeline),
    )
    chunks.extend(v_chunks)

    vo_label = "[vo_only]" if n_music > 0 else "[aout]"
    a_chunks, _ = _audio_chain(
        n, vo_offset, scene_list.audio.voiceover_gain_db,
        scene_list.audio.voiceover_cleanup,
        final_label=vo_label,
    )
    chunks.extend(a_chunks)

    if n_music > 0:
        music_labels: list[str] = []
        for i, cue in enumerate(music_cues):
            cue_input_idx = music_input_indices[i]
            cue_label = f"[m_{i}]"
            cue_total = _music_playback_duration(cue, scene_list.total_duration_sec)
            chunks.append(music_chunk(
                input_label=f"[{cue_input_idx}:a]",
                out_label=cue_label,
                mix=cue.mix,
                total_duration_sec=cue_total,
                start_sec=cue.start_sec,
                source_offset_sec=cue.source_offset_sec,
                voiceover_windows=voiceover_windows,
            ))
            music_labels.append(cue_label)

        if n_music == 1:
            music_bus = music_labels[0]
        else:
            # Mix all cues into a single [music_pre_duck] bus
            mix_inputs = "".join(music_labels)
            chunks.append(
                f"{mix_inputs}amix=inputs={n_music}:duration=longest:dropout_transition=0:"
                f"normalize=0[music_pre_duck]"
            )
            music_bus = "[music_pre_duck]"

        chunks.append(
            f"[vo_only]{music_bus}amix=inputs=2:duration=first:dropout_transition=0:"
            "normalize=0[aout]"
        )
    a_label = "[aout]"

    # Master polish before mapping:
    #   • final style pass, subtle sharpening, and clean video edge fades
    #   • final audio fades, voice-safe filtering, compression, loudness, limiting
    total = timeline.duration_sec
    chunks.append(
        f"{v_label}{_master_video_filter(scene_list.output.style, total_duration_sec=total)}"
        "[vout_master]"
    )
    chunks.append(
        f"{a_label}{_master_audio_filter(total_duration_sec=total)}[aout_master]"
    )
    v_label = "[vout_master]"
    a_label = "[aout_master]"

    # Long episodes fan out into many still-image, zoompan, xfade, drawtext, and
    # audio filters. FFmpeg's default filtergraph threading can initialize too
    # much of that graph at once on Windows, exhausting memory before the first
    # frame is emitted. Keep graph execution serial; encoding still uses its
    # normal codec threading.
    cmd.extend(["-filter_complex_threads", "1", "-filter_complex", ";".join(chunks)])
    cmd.extend(["-map", v_label, "-map", a_label])

    cmd.extend(_x264_output_args(
        scene_list.output, output_path, duration_sec=total, audio=True,
    ))
    return cmd


def build_chunked_stitch_command(
    scene_list: SceneList,
    scene_video_paths: list[Path],
    output_path: Path,
    *,
    timeline: EditTimeline | None = None,
) -> list[str]:
    """Build the final command for pre-rendered scene video chunks.

    The final graph is small: it consumes one video stream per scene, applies
    inter-scene transitions, then builds the same VO/music master as the normal
    one-shot command.
    """
    cmd: list[str] = ["ffmpeg", "-y"]
    timeline = timeline or timeline_from_scene_list(scene_list)
    all_scenes = _all_scenes(scene_list)
    if len(scene_video_paths) != len(all_scenes):
        raise ValueError(
            f"expected {len(all_scenes)} scene chunks, got {len(scene_video_paths)}"
        )

    for path in scene_video_paths:
        cmd.extend(["-i", path.as_posix()])

    vo_offset = len(scene_video_paths)
    for scene in all_scenes:
        cmd.extend(_audio_input_args(scene))

    music_cues = _timeline_music_cues(timeline)
    n_music = len(music_cues)
    voiceover_windows = _voiceover_windows(all_scenes)
    music_input_indices: list[int] = []
    for cue in music_cues:
        music_input_indices.append(vo_offset + len(all_scenes) + len(music_input_indices))
        cmd.extend(_music_input_args(cue))

    chunks: list[str] = []
    scene_labels: list[str] = []
    norm = (
        f"fps={scene_list.output.framerate},format={PIX_FMT},"
        f"settb=1/{scene_list.output.framerate},setpts=PTS-STARTPTS"
    )
    for i in range(len(scene_video_paths)):
        label = f"[v_scene_{i}]"
        chunks.append(f"[{i}:v]{norm}{label}")
        scene_labels.append(label)

    v_chunks, v_label = _video_chain(
        all_scenes,
        scene_list.output.framerate,
        transition_dur_sec=scene_list.output.transition_dur_sec,
        scene_labels=scene_labels,
        inter_scene_transitions=_timeline_inter_scene_transitions(timeline),
    )
    chunks.extend(v_chunks)

    vo_label = "[vo_only]" if n_music > 0 else "[aout]"
    a_chunks, _ = _audio_chain(
        len(all_scenes), vo_offset, scene_list.audio.voiceover_gain_db,
        scene_list.audio.voiceover_cleanup,
        final_label=vo_label,
    )
    chunks.extend(a_chunks)

    if n_music > 0:
        music_labels: list[str] = []
        for i, cue in enumerate(music_cues):
            cue_total = _music_playback_duration(cue, scene_list.total_duration_sec)
            cue_label = f"[m_{i}]"
            chunks.append(music_chunk(
                input_label=f"[{music_input_indices[i]}:a]",
                out_label=cue_label,
                mix=cue.mix,
                total_duration_sec=cue_total,
                start_sec=cue.start_sec,
                source_offset_sec=cue.source_offset_sec,
                voiceover_windows=voiceover_windows,
            ))
            music_labels.append(cue_label)

        if n_music == 1:
            music_bus = music_labels[0]
        else:
            mix_inputs = "".join(music_labels)
            chunks.append(
                f"{mix_inputs}amix=inputs={n_music}:duration=longest:dropout_transition=0:"
                f"normalize=0[music_pre_duck]"
            )
            music_bus = "[music_pre_duck]"

        chunks.append(
            f"[vo_only]{music_bus}amix=inputs=2:duration=first:dropout_transition=0:"
            "normalize=0[aout]"
        )

    total = timeline.duration_sec
    chunks.append(
        f"{v_label}{_master_video_filter(scene_list.output.style, total_duration_sec=total)}"
        "[vout_master]"
    )
    chunks.append(
        f"[aout]{_master_audio_filter(total_duration_sec=total)}[aout_master]"
    )

    cmd.extend(["-filter_complex_threads", "1", "-filter_complex", ";".join(chunks)])
    cmd.extend(["-map", "[vout_master]", "-map", "[aout_master]"])
    cmd.extend(_x264_output_args(
        scene_list.output, output_path, duration_sec=total, audio=True,
    ))
    return cmd


def build_visual_master_finalize_command(
    scene_list: SceneList,
    visual_master_path: Path,
    output_path: Path,
    *,
    timeline: EditTimeline | None = None,
) -> list[str]:
    """Mux a designed visual master with the existing SceneList audio contract."""

    cmd: list[str] = ["ffmpeg", "-y", "-i", visual_master_path.as_posix()]
    timeline = timeline or timeline_from_scene_list(scene_list)
    all_scenes = _all_scenes(scene_list)
    if not all_scenes:
        raise ValueError("visual-master finalization requires at least one scene")

    vo_offset = 1
    for scene in all_scenes:
        cmd.extend(_audio_input_args(scene))

    music_cues = _timeline_music_cues(timeline)
    music_input_indices: list[int] = []
    for cue in music_cues:
        music_input_indices.append(vo_offset + len(all_scenes) + len(music_input_indices))
        cmd.extend(_music_input_args(cue))

    total = timeline.duration_sec
    norm = (
        f"scale={scene_list.output.width}:{scene_list.output.height}:"
        "force_original_aspect_ratio=increase,"
        f"crop={scene_list.output.width}:{scene_list.output.height},"
        f"fps={scene_list.output.framerate},format={PIX_FMT},setsar=1,setpts=PTS-STARTPTS"
    )
    chunks = [f"[0:v]{norm}[v_master_input]"]
    vo_label = "[vo_only]" if music_cues else "[aout]"
    audio_chunks, _ = _audio_chain(
        len(all_scenes),
        vo_offset,
        scene_list.audio.voiceover_gain_db,
        scene_list.audio.voiceover_cleanup,
        final_label=vo_label,
    )
    chunks.extend(audio_chunks)

    if music_cues:
        voiceover_windows = _voiceover_windows(all_scenes)
        music_labels: list[str] = []
        for index, cue in enumerate(music_cues):
            label = f"[m_{index}]"
            chunks.append(
                music_chunk(
                    input_label=f"[{music_input_indices[index]}:a]",
                    out_label=label,
                    mix=cue.mix,
                    total_duration_sec=_music_playback_duration(cue, total),
                    start_sec=cue.start_sec,
                    source_offset_sec=cue.source_offset_sec,
                    voiceover_windows=voiceover_windows,
                )
            )
            music_labels.append(label)
        music_bus = music_labels[0]
        if len(music_labels) > 1:
            chunks.append(
                f"{''.join(music_labels)}amix=inputs={len(music_labels)}:"
                "duration=longest:dropout_transition=0:normalize=0[music_pre_duck]"
            )
            music_bus = "[music_pre_duck]"
        chunks.append(
            f"[vo_only]{music_bus}amix=inputs=2:duration=first:"
            "dropout_transition=0:normalize=0[aout]"
        )

    chunks.append(
        f"[v_master_input]{_master_video_filter(scene_list.output.style, total_duration_sec=total)},"
        f"scale=iw:ih:out_range=tv,format={PIX_FMT},setparams=range=tv"
        "[vout_master]"
    )
    chunks.append(f"[aout]{_master_audio_filter(total_duration_sec=total)}[aout_master]")
    cmd.extend(["-filter_complex_threads", "1", "-filter_complex", ";".join(chunks)])
    cmd.extend(["-map", "[vout_master]", "-map", "[aout_master]"])
    cmd.extend(_x264_output_args(scene_list.output, output_path, duration_sec=total, audio=True))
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
                result.append(_replace_clip_duration(c, per_implicit))
            else:
                result.append(c)
        return result

    # Exactly one implicit clip gets the remainder
    remainder = max(0.0, scene.duration_sec - explicit_total)
    result = []
    for c in clips:
        if c.duration_sec is None:
            result.append(_replace_clip_duration(c, remainder))
        else:
            result.append(c)
    return result


def _replace_clip_duration(clip: VisualClip, duration_sec: float) -> VisualClip:
    return VisualClip(
        visual=clip.visual,
        duration_sec=duration_sec,
        id=clip.id,
        shot_type=clip.shot_type,
        edit=clip.edit,
        camera=clip.camera,
        grade=clip.grade,
    )
