from __future__ import annotations

from dataclasses import asdict, dataclass, is_dataclass
from pathlib import Path
from typing import Any

from obify.core.models import MotionVisual, Scene, SceneList, StillVisual, VideoVisual, VisualClip
from obify.core.timeline import (
    EditTimeline,
    TimelineClip,
    TimelineMarker,
    TimelineTrack,
    TimelineTransition,
    TimelineTransitionType,
)


VIDEO_TRACK = "video_main"
VOICEOVER_TRACK = "audio_voiceover"
MUSIC_TRACK = "audio_music"
SFX_TRACK = "audio_sfx"
AMBIENCE_TRACK = "audio_ambience"
SILENCE_TRACK = "audio_silence"
XFADE_MIN_DUR_SEC = 0.05
AUDIO_LEAD_FALLBACK_SEC = 0.5


@dataclass(frozen=True)
class _SceneVideoTimeline:
    clips: list[TimelineClip]
    boundary_from_clip_ids: list[str]
    boundary_to_clip_ids: list[str]


@dataclass(frozen=True)
class _AudioCutWindow:
    boundary_sec: float
    previous_scene_id: str
    scene_id: str
    previous_clip_id: str | None
    first_clip_id: str | None
    j_cut_sec: float = 0.0
    l_cut_sec: float = 0.0


def timeline_from_scene_list(scene_list: SceneList) -> EditTimeline:
    """Compile the current renderer contract into an equivalent edit timeline.

    Phase 2 is intentionally conservative: it mirrors the existing SceneList
    timing without adding new cinematic behavior.
    """

    video_clips: list[TimelineClip] = []
    voiceover_clips: list[TimelineClip] = []
    music_clips: list[TimelineClip] = []
    sfx_clips: list[TimelineClip] = []
    ambience_clips: list[TimelineClip] = []
    silence_clips: list[TimelineClip] = []
    transitions: list[TimelineTransition] = []
    markers: list[TimelineMarker] = []

    cursor = 0.0
    previous_video_clip_id: str | None = None
    audio_cut_windows = audio_cut_windows_for_scenes(
        scene_list.scenes,
        default_duration_sec=scene_list.output.transition_dur_sec,
    )

    if scene_list.intro is not None:
        intro_start = cursor
        intro_end = intro_start + scene_list.intro.duration_sec
        intro_video = TimelineClip(
            id="intro_clip_01",
            kind="video",
            track_type="video",
            track=VIDEO_TRACK,
            scene_id="intro",
            source_path=scene_list.intro.visual_path,
            start_sec=round(intro_start, 6),
            end_sec=round(intro_end, 6),
            role="intro",
            timing_source="manifest",
            metadata={"source": "intro"},
        )
        video_clips.append(intro_video)
        _append_voice_or_silence(
            voiceover_clips,
            clip_id="intro_voiceover",
            scene_id="intro",
            start_sec=intro_start,
            end_sec=intro_end,
            voiceover_path=scene_list.intro.voiceover_path,
            role="intro",
        )
        markers.append(_marker("intro", intro_start, "Intro", kind="intro"))
        cursor = intro_end
        previous_video_clip_id = intro_video.id

    for scene_index, scene in enumerate(scene_list.scenes, start=1):
        markers.append(_marker(scene.id, scene.start_sec, scene.id, kind="scene"))
        scene_video = _scene_video_timeline(
            scene,
            scene_index=scene_index,
            silence_clips=silence_clips,
        )
        scene_video_clips = scene_video.clips
        video_clips.extend(scene_video_clips)
        transitions.extend(
            within_scene_transitions(
                scene,
                scene_video,
                transition_dur_sec=scene_list.output.transition_dur_sec,
            )
        )
        if scene.voiceover_path is not None:
            voiceover_clips.append(
                TimelineClip(
                    id=f"{scene.id}_voiceover",
                    kind="voiceover",
                    track_type="audio",
                    track=VOICEOVER_TRACK,
                    scene_id=scene.id,
                    source_path=scene.voiceover_path,
                    start_sec=round(scene.start_sec, 6),
                    end_sec=round(scene.start_sec + scene.duration_sec, 6),
                    role="voiceover",
                    timing_source="measured_voiceover",
                )
            )
        else:
            voiceover_clips.append(
                TimelineClip(
                    id=f"{scene.id}_silence",
                    kind="silence",
                    track_type="audio",
                    track=VOICEOVER_TRACK,
                    scene_id=scene.id,
                    start_sec=round(scene.start_sec, 6),
                    end_sec=round(scene.start_sec + scene.duration_sec, 6),
                    role="voiceover_gap",
                    timing_source="manifest",
                )
            )
        if previous_video_clip_id is not None:
            transitions.append(
                _scene_transition(
                    scene,
                    transition_id=f"{scene.id}_transition_in",
                    previous_clip_id=previous_video_clip_id,
                    to_clip_id=scene_video_clips[0].id if scene_video_clips else None,
                    default_duration_sec=scene_list.output.transition_dur_sec,
                )
            )
        if scene_video_clips:
            previous_video_clip_id = scene_video_clips[-1].id
        cursor = max(cursor, scene.start_sec + scene.duration_sec)

    if scene_list.outro is not None:
        outro_start = cursor
        outro_end = outro_start + scene_list.outro.duration_sec
        outro_video = TimelineClip(
            id="outro_clip_01",
            kind="video",
            track_type="video",
            track=VIDEO_TRACK,
            scene_id="outro",
            source_path=scene_list.outro.visual_path,
            start_sec=round(outro_start, 6),
            end_sec=round(outro_end, 6),
            role="outro",
            timing_source="manifest",
            metadata={"source": "outro"},
        )
        video_clips.append(outro_video)
        _append_voice_or_silence(
            voiceover_clips,
            clip_id="outro_voiceover",
            scene_id="outro",
            start_sec=outro_start,
            end_sec=outro_end,
            voiceover_path=scene_list.outro.voiceover_path,
            role="outro",
        )
        markers.append(_marker("outro", outro_start, "Outro", kind="outro"))

    for index, cue in enumerate(scene_list.audio.music, start=1):
        start_sec, end_sec, metadata = music_cue_timing(
            cue,
            timeline_duration_sec=scene_list.total_duration_sec,
            audio_cut_windows=audio_cut_windows,
        )
        if end_sec <= start_sec:
            continue
        music_clips.append(
            TimelineClip(
                id=f"music_{index:02d}",
                kind="music",
                track_type="audio",
                track=MUSIC_TRACK,
                source_path=cue.path,
                start_sec=round(start_sec, 6),
                end_sec=round(end_sec, 6),
                role=cue.mix.role,
                timing_source=cue.timing_source or "manifest",
                metadata=metadata,
            )
        )

    for index, cue in enumerate(scene_list.audio.sound_effects, start=1):
        start_sec, end_sec, metadata = sfx_cue_timing(
            cue,
            timeline_duration_sec=scene_list.total_duration_sec,
            audio_cut_windows=audio_cut_windows,
        )
        if end_sec <= start_sec:
            continue
        sfx_clips.append(
            TimelineClip(
                id=f"sfx_{index:02d}",
                kind="sfx",
                track_type="audio",
                track=SFX_TRACK,
                source_path=cue.path,
                start_sec=round(start_sec, 6),
                end_sec=round(end_sec, 6),
                role=cue.mix.role,
                timing_source=cue.timing_source or "manifest",
                metadata=metadata,
            )
        )

    for index, cue in enumerate(scene_list.audio.ambience, start=1):
        start_sec, end_sec, metadata = ambience_cue_timing(
            cue,
            timeline_duration_sec=scene_list.total_duration_sec,
            audio_cut_windows=audio_cut_windows,
        )
        if end_sec <= start_sec:
            continue
        ambience_clips.append(
            TimelineClip(
                id=f"ambience_{index:02d}",
                kind="ambience",
                track_type="audio",
                track=AMBIENCE_TRACK,
                source_path=cue.path,
                start_sec=round(start_sec, 6),
                end_sec=round(end_sec, 6),
                role=cue.mix.role,
                timing_source=cue.timing_source or "manifest",
                metadata=metadata,
            )
        )

    audio_tracks = [
        TimelineTrack(
            id=VOICEOVER_TRACK,
            type="audio",
            clips=tuple(voiceover_clips),
            role="voiceover",
        )
    ]
    if music_clips:
        audio_tracks.append(
            TimelineTrack(id=MUSIC_TRACK, type="audio", clips=tuple(music_clips), role="music")
        )
    if sfx_clips:
        audio_tracks.append(
            TimelineTrack(id=SFX_TRACK, type="audio", clips=tuple(sfx_clips), role="sfx")
        )
    if ambience_clips:
        audio_tracks.append(
            TimelineTrack(
                id=AMBIENCE_TRACK,
                type="audio",
                clips=tuple(ambience_clips),
                role="ambience",
            )
        )
    if silence_clips:
        audio_tracks.append(
            TimelineTrack(
                id=SILENCE_TRACK,
                type="audio",
                clips=tuple(silence_clips),
                role="intentional_silence",
            )
        )

    return EditTimeline(
        title=scene_list.title,
        slug=scene_list.slug,
        duration_sec=round(scene_list.total_duration_sec, 6),
        video_tracks=(
            TimelineTrack(id=VIDEO_TRACK, type="video", clips=tuple(video_clips), role="picture"),
        ),
        audio_tracks=tuple(audio_tracks),
        transitions=tuple(transitions),
        markers=tuple(markers),
        metadata={
            "source": "SceneList",
            "output": {
                "width": scene_list.output.width,
                "height": scene_list.output.height,
                "framerate": scene_list.output.framerate,
                "codec": scene_list.output.codec,
                "style": scene_list.output.style,
                "render_quality": scene_list.output.render_quality,
            },
        },
    )


def _scene_video_timeline(
    scene: Scene,
    *,
    scene_index: int,
    silence_clips: list[TimelineClip],
) -> _SceneVideoTimeline:
    clips: list[TimelineClip] = []
    visual_start_clip_ids: list[str] = []
    visual_end_clip_ids: list[str] = []
    cursor = scene.start_sec
    for clip_index, clip in enumerate(_resolve_clip_durations(scene), start=1):
        duration = float(clip.duration_sec or 0.0)
        clip_id = clip.id or f"{scene.id}_clip_{clip_index:02d}"
        hold_sec = _hold_after_sec(clip, duration)
        media_duration = duration - hold_sec
        visual_start_id = clip_id
        visual_end_id = clip_id
        if media_duration > 0:
            clips.append(
                TimelineClip(
                    id=clip_id,
                    kind="video",
                    track_type="video",
                    track=VIDEO_TRACK,
                    scene_id=scene.id,
                    source_path=_visual_path(clip),
                    start_sec=round(cursor, 6),
                    end_sec=round(cursor + media_duration, 6),
                    role=clip.shot_type,
                    timing_source="measured_voiceover" if scene.voiceover_path is not None else "manifest",
                    metadata={
                        "scene_index": scene_index,
                        "clip_index": clip_index,
                        "visual": _visual_metadata(clip),
                        "shot_type": clip.shot_type,
                        "edit": _settings_dict(clip.edit),
                        "camera": _settings_dict(clip.camera),
                        "grade": _settings_dict(clip.grade),
                    },
                )
            )
        if hold_sec > 0:
            hold_id = f"{clip_id}_hold"
            hold_start = cursor + media_duration
            clips.append(
                TimelineClip(
                    id=hold_id,
                    kind="hold",
                    track_type="video",
                    track=VIDEO_TRACK,
                    scene_id=scene.id,
                    start_sec=round(hold_start, 6),
                    end_sec=round(cursor + duration, 6),
                    role="hold",
                    timing_source="generated",
                    metadata={
                        "source_clip_id": clip_id,
                        "requested_hold_after_sec": clip.edit.hold_after_sec if clip.edit else 0.0,
                        "borrowed_from_clip_sec": round(hold_sec, 6),
                    },
                )
            )
            if media_duration <= 0:
                visual_start_id = hold_id
            visual_end_id = hold_id
        silence_sec = _silence_after_sec(clip, duration)
        if silence_sec > 0:
            silence_end = cursor + duration
            silence_clips.append(
                TimelineClip(
                    id=f"{clip_id}_silence_after",
                    kind="silence",
                    track_type="audio",
                    track=SILENCE_TRACK,
                    scene_id=scene.id,
                    start_sec=round(silence_end - silence_sec, 6),
                    end_sec=round(silence_end, 6),
                    role="intentional_silence",
                    timing_source="generated",
                    metadata={
                        "source_clip_id": clip_id,
                        "requested_silence_after_sec": clip.edit.silence_after_sec if clip.edit else 0.0,
                        "borrowed_from_clip_sec": round(silence_sec, 6),
                    },
                )
            )
        visual_start_clip_ids.append(visual_start_id)
        visual_end_clip_ids.append(visual_end_id)
        cursor += duration
    return _SceneVideoTimeline(
        clips=clips,
        boundary_from_clip_ids=visual_end_clip_ids[:-1],
        boundary_to_clip_ids=visual_start_clip_ids[1:],
    )


def _append_voice_or_silence(
    clips: list[TimelineClip],
    *,
    clip_id: str,
    scene_id: str,
    start_sec: float,
    end_sec: float,
    voiceover_path: Path | None,
    role: str,
) -> None:
    if voiceover_path is None:
        clips.append(
            TimelineClip(
                id=f"{clip_id}_silence",
                kind="silence",
                track_type="audio",
                track=VOICEOVER_TRACK,
                scene_id=scene_id,
                start_sec=round(start_sec, 6),
                end_sec=round(end_sec, 6),
                role=f"{role}_silence",
                timing_source="manifest",
            )
        )
        return
    clips.append(
        TimelineClip(
            id=clip_id,
            kind="voiceover",
            track_type="audio",
            track=VOICEOVER_TRACK,
            scene_id=scene_id,
            source_path=voiceover_path,
            start_sec=round(start_sec, 6),
            end_sec=round(end_sec, 6),
            role=role,
            timing_source="manifest",
        )
    )


def _scene_transition(
    scene: Scene,
    *,
    transition_id: str,
    previous_clip_id: str | None,
    to_clip_id: str | None,
    default_duration_sec: float,
) -> TimelineTransition:
    transition_type = scene.transition_in or "cut"
    transition_type, duration, metadata = inter_scene_transition_decision(
        transition_type,
        previous_duration_sec=scene.start_sec,
        scene_duration_sec=scene.duration_sec,
        default_duration_sec=default_duration_sec,
    )
    metadata = {"source": "scene.transition_in", **metadata}
    return TimelineTransition(
        id=transition_id,
        type=transition_type,
        track=VIDEO_TRACK,
        scene_id=scene.id,
        from_clip_id=previous_clip_id,
        to_clip_id=to_clip_id,
        start_sec=round(scene.start_sec, 6),
        duration_sec=round(duration, 6),
        metadata=metadata,
    )


def inter_scene_transition_decision(
    requested_type: str | None,
    *,
    previous_duration_sec: float,
    scene_duration_sec: float,
    default_duration_sec: float,
) -> tuple[TimelineTransitionType, float, dict[str, Any]]:
    transition_type = requested_type or "cut"
    if transition_type == "cut":
        return "cut", 0.0, {}
    duration = min(default_duration_sec, previous_duration_sec / 2.0, scene_duration_sec / 2.0)
    if duration < XFADE_MIN_DUR_SEC:
        return "cut", 0.0, {
            "requested_type": transition_type,
            "fallback": "duration_below_threshold",
        }
    return transition_type, duration, {}


def within_scene_transitions(
    scene: Scene,
    video_timeline: _SceneVideoTimeline,
    *,
    transition_dur_sec: float,
) -> list[TimelineTransition]:
    if len(scene.visuals) < 2:
        return []
    logical = [float(clip.duration_sec or 0.0) for clip in _resolve_clip_durations(scene)]
    requested = within_scene_boundary_transition_types(scene.visuals)
    boundary_durs = clamped_xfade_durations(logical, xfade_dur=transition_dur_sec)
    boundary_durs = apply_boundary_transition_styles(boundary_durs, requested)
    offsets = xfade_offsets(logical, boundary_durs=boundary_durs)
    transitions: list[TimelineTransition] = []
    for index, (transition_type, duration, offset) in enumerate(
        zip(requested, boundary_durs, offsets),
        start=1,
    ):
        final_type: TimelineTransitionType = transition_type
        metadata: dict[str, Any] = {
            "source": "visual.edit",
            "boundary_index": index,
        }
        if duration == 0.0:
            final_type = "cut"
            if transition_type != "cut":
                metadata["requested_type"] = transition_type
                metadata["fallback"] = "duration_below_threshold"
        transitions.append(
            TimelineTransition(
                id=f"{scene.id}_clip_{index:02d}_to_{index + 1:02d}",
                type=final_type,
                track=VIDEO_TRACK,
                scene_id=scene.id,
                from_clip_id=(
                    video_timeline.boundary_from_clip_ids[index - 1]
                    if index - 1 < len(video_timeline.boundary_from_clip_ids)
                    else None
                ),
                to_clip_id=(
                    video_timeline.boundary_to_clip_ids[index - 1]
                    if index - 1 < len(video_timeline.boundary_to_clip_ids)
                    else None
                ),
                start_sec=round(scene.start_sec + offset, 6),
                duration_sec=round(duration, 6),
                metadata=metadata,
            )
        )
    return transitions


def within_scene_boundary_transition_types(clips: list[VisualClip]) -> list[TimelineTransitionType]:
    if len(clips) < 2:
        return []
    return [
        visual_boundary_transition(left, right)
        for left, right in zip(clips, clips[1:])
    ]


def visual_boundary_transition(left: VisualClip, right: VisualClip) -> TimelineTransitionType:
    left_style = left.edit.cut_style if left.edit is not None else "normal"
    right_style = right.edit.cut_style if right.edit is not None else "normal"
    left_emphasis = left.edit.emphasis if left.edit is not None else "medium"
    right_emphasis = right.edit.emphasis if right.edit is not None else "medium"

    if "hard" in {left_style, right_style}:
        return "cut"
    if right_style == "picture_first":
        return "wipe_left"
    if right_style == "audio_first":
        return "fade"
    if left_style == "delayed" or left_emphasis == "high":
        return "fade"
    if right.shot_type == "establishing" and left.shot_type in {"detail", "closeup", "reaction"}:
        return "slide_right"
    if right.shot_type in {"detail", "insert"}:
        return "wipe_left"
    if right_emphasis == "high":
        return "fade"
    return "dissolve"


def clamped_xfade_durations(logical_durs: list[float], *, xfade_dur: float) -> list[float]:
    n = len(logical_durs)
    if n < 2:
        return []
    out: list[float] = []
    for k in range(n - 1):
        left = logical_durs[k]
        right = logical_durs[k + 1]
        d = min(xfade_dur, left / 2.0, right / 2.0)
        if d < XFADE_MIN_DUR_SEC:
            out.append(0.0)
        else:
            out.append(d)
    return out


def apply_boundary_transition_styles(
    boundary_durs: list[float],
    boundary_transitions: list[TimelineTransitionType],
) -> list[float]:
    if len(boundary_durs) != len(boundary_transitions):
        raise ValueError(
            f"boundary_durs/boundary_transitions length mismatch: "
            f"{len(boundary_durs)} != {len(boundary_transitions)}"
        )
    return [
        0.0 if transition == "cut" else duration
        for duration, transition in zip(boundary_durs, boundary_transitions)
    ]


def xfade_offsets(logical_durs: list[float], *, boundary_durs: list[float]) -> list[float]:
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


def effective_input_durations(
    logical_durs: list[float],
    *,
    boundary_durs: list[float],
) -> list[float]:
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


def audio_cut_windows_for_scenes(
    scenes: list[Scene],
    *,
    default_duration_sec: float,
) -> list[_AudioCutWindow]:
    windows: list[_AudioCutWindow] = []
    audio_shift_sec = max(default_duration_sec, AUDIO_LEAD_FALLBACK_SEC)
    for previous, current in zip(scenes, scenes[1:]):
        first_clip = current.visuals[0] if current.visuals else None
        previous_clip = previous.visuals[-1] if previous.visuals else None
        first_style = first_clip.edit.cut_style if first_clip and first_clip.edit else "normal"
        windows.append(
            _AudioCutWindow(
                boundary_sec=current.start_sec,
                previous_scene_id=previous.id,
                scene_id=current.id,
                previous_clip_id=previous_clip.id if previous_clip else None,
                first_clip_id=first_clip.id if first_clip else None,
                j_cut_sec=audio_shift_sec if first_style == "audio_first" else 0.0,
                l_cut_sec=audio_shift_sec if first_style == "picture_first" else 0.0,
            )
        )
    return windows


def music_cue_timing(
    cue,
    *,
    timeline_duration_sec: float,
    audio_cut_windows: list[_AudioCutWindow],
) -> tuple[float, float, dict[str, Any]]:
    start_sec = float(cue.start_sec)
    end_sec = _clipped_end(start_sec, cue.duration_sec, timeline_duration_sec)
    metadata = _audio_cue_metadata(cue)
    for window in audio_cut_windows:
        if window.j_cut_sec > 0 and _music_starts_at_window(cue, window, start_sec):
            adjusted_start = max(0.0, start_sec - window.j_cut_sec)
            if adjusted_start < start_sec:
                metadata["j_cut"] = {
                    "boundary_sec": round(window.boundary_sec, 6),
                    "lead_sec": round(start_sec - adjusted_start, 6),
                    "scene_id": window.scene_id,
                    "original_start_sec": round(start_sec, 6),
                }
                start_sec = adjusted_start
        if window.l_cut_sec > 0 and _music_ends_at_window(cue, window, end_sec):
            adjusted_end = min(timeline_duration_sec, end_sec + window.l_cut_sec)
            if adjusted_end > end_sec:
                metadata["l_cut"] = {
                    "boundary_sec": round(window.boundary_sec, 6),
                    "tail_sec": round(adjusted_end - end_sec, 6),
                    "scene_id": window.previous_scene_id,
                    "original_end_sec": round(end_sec, 6),
                }
                end_sec = adjusted_end
    return start_sec, end_sec, metadata


def sfx_cue_timing(
    cue,
    *,
    timeline_duration_sec: float,
    audio_cut_windows: list[_AudioCutWindow],
) -> tuple[float, float, dict[str, Any]]:
    start_sec = float(cue.start_sec)
    end_sec = _clipped_end(start_sec, cue.duration_sec, timeline_duration_sec)
    metadata = _audio_cue_metadata(cue)
    for window in audio_cut_windows:
        if window.j_cut_sec > 0 and _sfx_starts_at_window(cue, window, start_sec):
            adjusted_start = max(0.0, start_sec - window.j_cut_sec)
            if adjusted_start < start_sec:
                metadata["j_cut"] = {
                    "boundary_sec": round(window.boundary_sec, 6),
                    "lead_sec": round(start_sec - adjusted_start, 6),
                    "scene_id": window.scene_id,
                    "original_start_sec": round(start_sec, 6),
                }
                start_sec = adjusted_start
        if window.l_cut_sec > 0 and _sfx_ends_at_window(cue, window, end_sec):
            adjusted_end = min(timeline_duration_sec, end_sec + window.l_cut_sec)
            if adjusted_end > end_sec:
                metadata["l_cut"] = {
                    "boundary_sec": round(window.boundary_sec, 6),
                    "tail_sec": round(adjusted_end - end_sec, 6),
                    "scene_id": window.previous_scene_id,
                    "original_end_sec": round(end_sec, 6),
                }
            end_sec = adjusted_end
    return start_sec, end_sec, metadata


def ambience_cue_timing(
    cue,
    *,
    timeline_duration_sec: float,
    audio_cut_windows: list[_AudioCutWindow],
) -> tuple[float, float, dict[str, Any]]:
    start_sec = float(cue.start_sec)
    end_sec = _clipped_end(start_sec, cue.duration_sec, timeline_duration_sec)
    metadata = _audio_cue_metadata(cue)
    has_manual_lead = getattr(cue, "starts_before_scene_sec", 0.0) > 0
    has_manual_tail = getattr(cue, "ends_after_scene_sec", 0.0) > 0
    for window in audio_cut_windows:
        if (
            window.j_cut_sec > 0
            and not has_manual_lead
            and _music_starts_at_window(cue, window, start_sec)
        ):
            adjusted_start = max(0.0, start_sec - window.j_cut_sec)
            if adjusted_start < start_sec:
                metadata["j_cut"] = {
                    "boundary_sec": round(window.boundary_sec, 6),
                    "lead_sec": round(start_sec - adjusted_start, 6),
                    "scene_id": window.scene_id,
                    "original_start_sec": round(start_sec, 6),
                }
                start_sec = adjusted_start
        if (
            window.l_cut_sec > 0
            and not has_manual_tail
            and _music_ends_at_window(cue, window, end_sec)
        ):
            adjusted_end = min(timeline_duration_sec, end_sec + window.l_cut_sec)
            if adjusted_end > end_sec:
                metadata["l_cut"] = {
                    "boundary_sec": round(window.boundary_sec, 6),
                    "tail_sec": round(adjusted_end - end_sec, 6),
                    "scene_id": window.previous_scene_id,
                    "original_end_sec": round(end_sec, 6),
                }
                end_sec = adjusted_end
    return start_sec, end_sec, metadata


def _music_starts_at_window(cue, window: _AudioCutWindow, start_sec: float) -> bool:
    return cue.start_scene_id == window.scene_id or _near(start_sec, window.boundary_sec)


def _music_ends_at_window(cue, window: _AudioCutWindow, end_sec: float) -> bool:
    return cue.end_scene_id == window.previous_scene_id or _near(end_sec, window.boundary_sec)


def _sfx_starts_at_window(cue, window: _AudioCutWindow, start_sec: float) -> bool:
    return cue.start_clip_id == window.first_clip_id or _near(start_sec, window.boundary_sec)


def _sfx_ends_at_window(cue, window: _AudioCutWindow, end_sec: float) -> bool:
    return cue.end_clip_id == window.previous_clip_id or _near(end_sec, window.boundary_sec)


def _near(left: float, right: float, *, tolerance: float = 0.001) -> bool:
    return abs(left - right) <= tolerance


def _hold_after_sec(clip: VisualClip, duration_sec: float) -> float:
    if clip.edit is None or clip.edit.hold_after_sec <= 0:
        return 0.0
    return min(float(clip.edit.hold_after_sec), max(0.0, duration_sec))


def _silence_after_sec(clip: VisualClip, duration_sec: float) -> float:
    if clip.edit is None or clip.edit.silence_after_sec <= 0:
        return 0.0
    return min(float(clip.edit.silence_after_sec), max(0.0, duration_sec))


def _resolve_clip_durations(scene: Scene) -> list[VisualClip]:
    explicit_total = sum(c.duration_sec for c in scene.visuals if c.duration_sec is not None)
    implicit_clips = [c for c in scene.visuals if c.duration_sec is None]
    if not implicit_clips:
        return list(scene.visuals)
    if len(implicit_clips) > 1:
        remainder = max(0.0, scene.duration_sec - explicit_total)
        per_implicit = remainder / len(implicit_clips)
        return [
            _clip_with_duration(clip, per_implicit if clip.duration_sec is None else clip.duration_sec)
            for clip in scene.visuals
        ]
    remainder = max(0.0, scene.duration_sec - explicit_total)
    return [
        _clip_with_duration(clip, remainder if clip.duration_sec is None else clip.duration_sec)
        for clip in scene.visuals
    ]


def _clip_with_duration(clip: VisualClip, duration_sec: float | None) -> VisualClip:
    return VisualClip(
        visual=clip.visual,
        duration_sec=duration_sec,
        id=clip.id,
        shot_type=clip.shot_type,
        edit=clip.edit,
        camera=clip.camera,
        grade=clip.grade,
    )


def _visual_path(clip: VisualClip) -> Path:
    visual = clip.visual
    if isinstance(visual, (StillVisual, MotionVisual, VideoVisual)):
        return visual.path
    raise TypeError(f"unknown visual: {visual!r}")


def _visual_metadata(clip: VisualClip) -> dict[str, Any]:
    visual = clip.visual
    if isinstance(visual, StillVisual):
        return {
            "type": "still",
            "ken_burns": visual.ken_burns,
            "fit": visual.fit,
        }
    if isinstance(visual, MotionVisual):
        return {
            "type": "motion",
            "fit": visual.fit,
        }
    if isinstance(visual, VideoVisual):
        return {
            "type": "video",
            "fit": visual.fit,
        }
    return {"type": type(visual).__name__}


def _audio_cue_metadata(cue) -> dict[str, Any]:
    payload = {
        "mix": _settings_dict(cue.mix),
        "loop": cue.loop,
        "start_scene_id": getattr(cue, "start_scene_id", None),
        "end_scene_id": getattr(cue, "end_scene_id", None),
        "start_clip_id": getattr(cue, "start_clip_id", None),
        "end_clip_id": getattr(cue, "end_clip_id", None),
        "starts_before_scene_sec": getattr(cue, "starts_before_scene_sec", None),
        "ends_after_scene_sec": getattr(cue, "ends_after_scene_sec", None),
        "source_offset_sec": getattr(cue, "source_offset_sec", 0.0),
    }
    return {key: value for key, value in payload.items() if value is not None}


def _settings_dict(value: Any) -> dict[str, Any] | None:
    if value is None:
        return None
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, dict):
        return dict(value)
    return None


def _marker(marker_id: str, start_sec: float, label: str, *, kind: str) -> TimelineMarker:
    return TimelineMarker(
        id=marker_id,
        scene_id=marker_id,
        start_sec=round(start_sec, 6),
        label=label,
        kind=kind,
    )


def _clipped_end(start_sec: float, duration_sec: float, timeline_duration_sec: float) -> float:
    return min(start_sec + duration_sec, timeline_duration_sec)
