from pathlib import Path
from dataclasses import dataclass, replace

from obify.core.asset_resolver import resolve_asset
from obify.core.duration import probe_duration_sec
from obify.core.manifest import (
    ManifestModel,
    GeneratedMotionVisualClipSpec,
    GeneratedMotionVisualSpec,
    GeneratedVideoVisualClipSpec,
    GeneratedVideoVisualSpec,
    GeneratedStillVisualClipSpec,
    GeneratedVoiceoverSpec,
    StillVisualSpec,
    MotionVisualSpec,
    StillVisualClipSpec,
    MotionVisualClipSpec,
    VideoVisualSpec,
    VideoVisualClipSpec,
    load_manifest,
)
from obify.core.models import (
    AmbienceSettings,
    AudioMixSettings,
    AudioSettings,
    CameraSettings,
    EditSettings,
    GradeSettings,
    IntroOutro,
    MotionVisual,
    MusicSettings,
    OutputSettings,
    Scene,
    SceneList,
    SoundEffectSettings,
    StillVisual,
    TextOverlay,
    VideoVisual,
    Visual,
    VisualClip,
    VoiceoverCleanupSettings,
)
from obify.core.sentence_timing import (
    infer_visual_durations,
    infer_visual_durations_from_anchors,
)
from obify.core.settings import Settings
from obify.core.transcription import transcribe  # Whisper itself is lazy-loaded inside transcription.py
from obify.generation.timing import load_voiceover_alignment_cache, load_voiceover_timing_cache


class AssemblerError(RuntimeError):
    """Raised when the assembler cannot build a scene."""


@dataclass(frozen=True)
class _ResolvedMusicCue:
    spec: object
    start_sec: float
    duration_sec: float | None
    mix: AudioMixSettings
    loop: bool
    timing_source: str | None = None


def _output_settings(spec) -> OutputSettings:
    w_str, h_str = spec.resolution.split("x")
    return OutputSettings(
        width=int(w_str),
        height=int(h_str),
        framerate=spec.framerate,
        codec=spec.codec,
        transition_dur_sec=spec.transition_dur_sec,
        style=spec.style,
        default_ken_burns=spec.default_ken_burns,
        ken_burns_quality=spec.ken_burns_quality,
        render_quality=spec.render_quality,
    )


def _asset_root_for_manifest_base(base: Path) -> Path:
    """Return the trusted asset root for a manifest directory.

    Channel videos live at `<channel>/videos/<slug>`. Those manifests may
    reference shared channel assets such as `../../assets/stills/ident-card.png`.
    Standalone manifests keep the narrower video-folder root.
    """
    if base.parent.name == "videos":
        return base.parent.parent
    return base


def _resolve_asset(rel_path: str, *, base: Path, asset_root: Path) -> Path:
    return resolve_asset(rel_path, base=base, allowed_base=asset_root)


def _visual(
    spec,
    base: Path,
    asset_root: Path,
    default_ken_burns=None,
    clip_id: str | None = None,
    prefer_depthflow_motion: bool = False,
) -> Visual:
    if isinstance(spec, (StillVisualSpec, StillVisualClipSpec)):
        abs_path = _resolve_asset(spec.path, base=base, asset_root=asset_root)
        kb = spec.ken_burns if spec.ken_burns is not None else default_ken_burns
        return StillVisual(path=abs_path, ken_burns=kb, fit=spec.fit)
    if isinstance(spec, GeneratedStillVisualClipSpec):
        motion_path = _generated_still_motion_path(
            clip_id,
            spec,
            base=base,
            asset_root=asset_root,
            prefer_depthflow_motion=prefer_depthflow_motion,
        )
        if motion_path is not None:
            return MotionVisual(path=motion_path, fit="trim")
        abs_path = _resolve_asset(spec.output, base=base, asset_root=asset_root)
        kb = spec.ken_burns if spec.ken_burns is not None else default_ken_burns
        return StillVisual(path=abs_path, ken_burns=kb, fit=spec.fit)
    if isinstance(spec, (MotionVisualSpec, MotionVisualClipSpec)):
        abs_path = _resolve_asset(spec.path, base=base, asset_root=asset_root)
        return MotionVisual(path=abs_path, fit=spec.fit)
    if isinstance(spec, (VideoVisualSpec, VideoVisualClipSpec)):
        abs_path = _resolve_asset(spec.path, base=base, asset_root=asset_root)
        return VideoVisual(path=abs_path, fit=spec.fit)
    if isinstance(spec, (GeneratedMotionVisualSpec, GeneratedMotionVisualClipSpec)):
        abs_path = _resolve_asset(spec.output, base=base, asset_root=asset_root)
        return MotionVisual(path=abs_path, fit=spec.fit)
    if isinstance(spec, (GeneratedVideoVisualSpec, GeneratedVideoVisualClipSpec)):
        abs_path = _resolve_asset(spec.output, base=base, asset_root=asset_root)
        return VideoVisual(path=abs_path, fit=spec.fit)
    raise TypeError(f"unknown visual spec: {spec!r}")


def _generated_still_motion_path(
    clip_id: str | None,
    spec: GeneratedStillVisualClipSpec,
    *,
    base: Path,
    asset_root: Path,
    prefer_depthflow_motion: bool,
) -> Path | None:
    if not prefer_depthflow_motion or clip_id is None:
        return None
    if spec.camera is None and (spec.ken_burns is None or spec.ken_burns == "hold"):
        return None
    path = _resolve_asset(f"assets/motion/{clip_id}.mp4", base=base, asset_root=asset_root)
    return path if path.exists() else None


def _voiceover_path(spec, *, base: Path, asset_root: Path) -> Path:
    if isinstance(spec, GeneratedVoiceoverSpec):
        return _resolve_asset(spec.output, base=base, asset_root=asset_root)
    return _resolve_asset(spec, base=base, asset_root=asset_root)


def _text_overlay(spec) -> TextOverlay:
    return TextOverlay(
        text=spec.text,
        start_sec=spec.start_sec,
        duration_sec=spec.duration_sec,
        kind=spec.kind,
        position=spec.position,
    )


def _edit_settings(spec) -> EditSettings | None:
    if spec is None:
        return None
    return EditSettings(
        emphasis=spec.emphasis,
        hold_after_sec=spec.hold_after_sec,
        silence_after_sec=spec.silence_after_sec,
        cut_style=spec.cut_style,
    )


def _camera_settings(spec) -> CameraSettings | None:
    if spec is None:
        return None
    return CameraSettings(
        move=spec.move,
        intensity=spec.intensity,
        anchor=spec.anchor,
        settle_last_sec=spec.settle_last_sec,
    )


def _grade_settings(spec) -> GradeSettings | None:
    if spec is None:
        return None
    return GradeSettings(
        temperature=spec.temperature,
        contrast=spec.contrast,
        saturation=spec.saturation,
        vignette=spec.vignette,
        grain=spec.grain,
    )


def _visual_clip_metadata(spec) -> dict:
    return {
        "shot_type": getattr(spec, "shot_type", None),
        "edit": _edit_settings(getattr(spec, "edit", None)),
        "camera": _camera_settings(getattr(spec, "camera", None)),
        "grade": _grade_settings(getattr(spec, "grade", None)),
    }


def _text_overlays(scene_spec) -> list[TextOverlay]:
    overlays = [_text_overlay(spec) for spec in scene_spec.text_overlays]
    if scene_spec.title_card is None:
        return overlays
    if isinstance(scene_spec.title_card, str):
        overlays.insert(0, TextOverlay(
            text=scene_spec.title_card,
            start_sec=0.0,
            duration_sec=3.0,
            kind="title",
            position="center",
        ))
    else:
        title = _text_overlay(scene_spec.title_card)
        overlays.insert(0, TextOverlay(
            text=title.text,
            start_sec=title.start_sec,
            duration_sec=title.duration_sec or 3.0,
            kind="title",
            position=title.position,
        ))
    return overlays


def _distribute_durations(raw_clips, scene_duration: float) -> list[float]:
    """Return per-visual durations for scenes without clip anchors."""
    if not raw_clips:
        return []
    return [scene_duration / len(raw_clips)] * len(raw_clips)


def _visual_clips(
    scene_spec,
    base: Path,
    asset_root: Path,
    scene_duration: float,
    voiceover_path: Path | None = None,
    voiceover_alignment=None,
    settings: Settings | None = None,
    default_ken_burns=None,
    prefer_depthflow_motion: bool = False,
    status_cb=None,
) -> list[VisualClip]:
    """Convert normalised manifest visuals into timeline clips.

    Single-visual scenes fill the full measured scene duration. Multi-visual
    voiceover scenes prefer clip anchors when present, with legacy sentence
    timing and remainder distribution kept for older manifests.
    """
    raw_clips = scene_spec.visuals  # always a list after manifest normalisation
    if len(raw_clips) > 1:
        explicit = [getattr(vc, "duration_sec", None) for vc in raw_clips]
        if all(duration is not None for duration in explicit):
            total_explicit = sum(float(duration) for duration in explicit)
            scale = scene_duration / total_explicit if total_explicit > 0 else 1.0
            return [
                VisualClip(
                    id=_visual_clip_id(scene_spec.id, index, vc),
                    visual=_visual(
                        vc,
                        base=base,
                        asset_root=asset_root,
                        default_ken_burns=default_ken_burns,
                        clip_id=_visual_clip_id(scene_spec.id, index, vc),
                        prefer_depthflow_motion=prefer_depthflow_motion,
                    ),
                    duration_sec=round(float(duration) * scale, 6),
                    **_visual_clip_metadata(vc),
                )
                for index, (vc, duration) in enumerate(zip(raw_clips, explicit), start=1)
            ]
        if any(duration is not None for duration in explicit):
            explicit_total = sum(float(duration or 0.0) for duration in explicit)
            implicit_count = sum(1 for duration in explicit if duration is None)
            implicit_duration = (
                max(0.0, scene_duration - explicit_total) / implicit_count
                if implicit_count
                else 0.0
            )
            durations = [
                float(duration) if duration is not None else implicit_duration
                for duration in explicit
            ]
            return [
                VisualClip(
                    id=_visual_clip_id(scene_spec.id, index, vc),
                    visual=_visual(
                        vc,
                        base=base,
                        asset_root=asset_root,
                        default_ken_burns=default_ken_burns,
                        clip_id=_visual_clip_id(scene_spec.id, index, vc),
                        prefer_depthflow_motion=prefer_depthflow_motion,
                    ),
                    duration_sec=d,
                    **_visual_clip_metadata(vc),
                )
                for index, (vc, d) in enumerate(zip(raw_clips, durations), start=1)
            ]
        if voiceover_path is None:
            raise AssemblerError(
                f"scene {scene_spec.id!r}: multi-visual timing requires a voiceover path"
            )
        transcription = voiceover_alignment
        if transcription is None:
            if status_cb:
                status_cb(f"transcribing {scene_spec.id}")
            transcription = transcribe(
                voiceover_path,
                cache_dir=getattr(settings, "whisper_cache_dir", None),
            )
        if status_cb:
            status_cb(f"inferring visual timing for {scene_spec.id}")
        durations = infer_visual_durations_from_anchors(
            raw_clips,
            transcription,
            scene_duration,
        )
        if durations is None:
            durations = infer_visual_durations(
                len(raw_clips),
                transcription,
                scene_duration,
            )

        return [
            VisualClip(
                id=_visual_clip_id(scene_spec.id, index, vc),
                visual=_visual(
                    vc,
                    base=base,
                    asset_root=asset_root,
                    default_ken_burns=default_ken_burns,
                    clip_id=_visual_clip_id(scene_spec.id, index, vc),
                    prefer_depthflow_motion=prefer_depthflow_motion,
                ),
                duration_sec=d,
                **_visual_clip_metadata(vc),
            )
            for index, (vc, d) in enumerate(zip(raw_clips, durations), start=1)
        ]

    durations = [
        getattr(vc, "duration_sec", None) or distributed
        for vc, distributed in zip(raw_clips, _distribute_durations(raw_clips, scene_duration))
    ]
    return [
        VisualClip(
            id=_visual_clip_id(scene_spec.id, index, vc),
            visual=_visual(
                vc,
                base=base,
                asset_root=asset_root,
                default_ken_burns=default_ken_burns,
                clip_id=_visual_clip_id(scene_spec.id, index, vc),
                prefer_depthflow_motion=prefer_depthflow_motion,
            ),
            duration_sec=d,
            **_visual_clip_metadata(vc),
        )
        for index, (vc, d) in enumerate(zip(raw_clips, durations), start=1)
    ]


def _visual_clip_id(scene_id: str, index: int, spec) -> str:
    return spec.id or f"{scene_id}_clip_{index:02d}"


def _audio(
    spec,
    base: Path,
    asset_root: Path,
    total_duration_sec: float,
    scenes: list[Scene],
    window: tuple[float, float] | None = None,
) -> AudioSettings:
    scene_map = {scene.id: scene for scene in scenes}
    clip_windows = _visual_clip_windows(scenes)
    music: list[MusicSettings] = []
    for cue in _resolved_music_cues(spec.music, total_duration_sec, scenes):
        ms = cue.spec
        start_sec = cue.start_sec
        duration_sec = cue.duration_sec
        timing_source = cue.timing_source
        start_scene_id = ms.start_scene_id
        end_scene_id = ms.end_scene_id or start_scene_id
        if start_scene_id:
            start_scene = scene_map.get(start_scene_id)
            end_scene = scene_map.get(end_scene_id)
            if start_scene is None:
                raise ValueError(
                    f"music cue {ms.path!r} references unknown start_scene_id {start_scene_id!r}"
                )
            if end_scene is None:
                raise ValueError(
                    f"music cue {ms.path!r} references unknown end_scene_id {end_scene_id!r}"
                )
            start_index = scenes.index(start_scene)
            end_index = scenes.index(end_scene)
            if end_index < start_index:
                raise ValueError(
                    f"music cue {ms.path!r} ends before it starts: "
                    f"{start_scene_id!r} -> {end_scene_id!r}"
                )
            start_sec = start_scene.start_sec
            duration_sec = round(
                (end_scene.start_sec + end_scene.duration_sec) - start_scene.start_sec,
                2,
            )
            timing_source = "measured_voiceover"
        if duration_sec is None:
            raise ValueError(
                f"music cue {ms.path!r} with role {ms.role!r} did not resolve duration_sec"
            )
        if not _overlaps_window(start_sec, duration_sec, window):
            continue
        path = _resolve_asset(ms.path, base=base, asset_root=asset_root)
        music.append(MusicSettings(
            path=path,
            mix=cue.mix,
            start_scene_id=start_scene_id,
            end_scene_id=end_scene_id,
            timing_source=timing_source,
            loop=True if start_scene_id and ms.role == "bed" else cue.loop,
            start_sec=start_sec,
            duration_sec=duration_sec,
        ))
    sound_effects: list[SoundEffectSettings] = []
    for effect in spec.sound_effects:
        start_sec = effect.start_sec
        duration_sec = effect.duration_sec
        timing_source = None
        start_clip_id = effect.start_clip_id
        end_clip_id = effect.end_clip_id or start_clip_id
        if start_clip_id:
            start_window = clip_windows.get(start_clip_id)
            end_window = clip_windows.get(end_clip_id)
            if start_window is None:
                raise ValueError(
                    f"sound effect {effect.path!r} references unknown start_clip_id {start_clip_id!r}"
                )
            if end_window is None:
                raise ValueError(
                    f"sound effect {effect.path!r} references unknown end_clip_id {end_clip_id!r}"
                )
            if end_window[0] < start_window[0]:
                raise ValueError(
                    f"sound effect {effect.path!r} ends before it starts: "
                    f"{start_clip_id!r} -> {end_clip_id!r}"
                )
            start_sec = start_window[0]
            duration_sec = round(end_window[0] + end_window[1] - start_window[0], 2)
            timing_source = "measured_visual_clip"
        if duration_sec is None:
            raise ValueError(
                f"sound effect {effect.path!r} did not resolve duration_sec"
            )
        if not _overlaps_window(start_sec, duration_sec, window):
            continue
        path = _resolve_asset(effect.path, base=base, asset_root=asset_root)
        sound_effects.append(SoundEffectSettings(
            path=path,
            mix=_mix_settings(effect.mix),
            start_clip_id=start_clip_id,
            end_clip_id=end_clip_id,
            timing_source=timing_source,
            loop=effect.loop,
            start_sec=start_sec,
            duration_sec=duration_sec,
        ))
    ambience: list[AmbienceSettings] = []
    for bed in spec.ambience:
        start_sec = bed.start_sec
        duration_sec = bed.duration_sec
        timing_source = None
        start_scene_id = bed.start_scene_id
        end_scene_id = bed.end_scene_id or start_scene_id
        if start_scene_id:
            start_scene = scene_map.get(start_scene_id)
            end_scene = scene_map.get(end_scene_id)
            if start_scene is None:
                raise ValueError(
                    f"ambience cue {bed.path!r} references unknown start_scene_id {start_scene_id!r}"
                )
            if end_scene is None:
                raise ValueError(
                    f"ambience cue {bed.path!r} references unknown end_scene_id {end_scene_id!r}"
                )
            start_index = scenes.index(start_scene)
            end_index = scenes.index(end_scene)
            if end_index < start_index:
                raise ValueError(
                    f"ambience cue {bed.path!r} ends before it starts: "
                    f"{start_scene_id!r} -> {end_scene_id!r}"
                )
            start_sec = max(0.0, start_scene.start_sec - bed.starts_before_scene_sec)
            end_sec = min(
                total_duration_sec,
                end_scene.start_sec + end_scene.duration_sec + bed.ends_after_scene_sec,
            )
            duration_sec = round(end_sec - start_sec, 2)
            timing_source = "measured_voiceover"
        if duration_sec is None:
            raise ValueError(
                f"ambience cue {bed.path!r} did not resolve duration_sec"
            )
        if not _overlaps_window(start_sec, duration_sec, window):
            continue
        path = _resolve_asset(bed.path, base=base, asset_root=asset_root)
        ambience.append(AmbienceSettings(
            path=path,
            mix=_mix_settings(bed.mix),
            start_scene_id=start_scene_id,
            end_scene_id=end_scene_id,
            timing_source=timing_source,
            loop=bed.loop,
            start_sec=start_sec,
            duration_sec=duration_sec,
            starts_before_scene_sec=bed.starts_before_scene_sec,
            ends_after_scene_sec=bed.ends_after_scene_sec,
        ))
    cleanup = VoiceoverCleanupSettings(
        enabled=spec.voiceover_cleanup.enabled,
        highpass_hz=spec.voiceover_cleanup.highpass_hz,
        noise_floor_db=spec.voiceover_cleanup.noise_floor_db,
    )
    return AudioSettings(
        music=music,
        sound_effects=sound_effects,
        ambience=ambience,
        voiceover_gain_db=spec.voiceover_gain_db,
        voiceover_cleanup=cleanup,
    )


def _overlaps_window(
    start_sec: float,
    duration_sec: float,
    window: tuple[float, float] | None,
) -> bool:
    if window is None:
        return True
    return start_sec < window[1] and start_sec + duration_sec > window[0]


def _resolved_music_cues(
    music_specs,
    total_duration_sec: float,
    scenes: list[Scene],
) -> list[_ResolvedMusicCue]:
    anchored = [
        _ResolvedMusicCue(
            spec=ms,
            start_sec=ms.start_sec or 0.0,
            duration_sec=ms.duration_sec,
            mix=_mix_settings(ms.mix),
            loop=ms.loop,
        )
        for ms in music_specs
        if ms.start_scene_id or ms.end_scene_id
    ]
    floating_specs = [
        ms for ms in music_specs
        if not ms.start_scene_id and not ms.end_scene_id
    ]
    floating = _resolve_floating_music_cues(
        floating_specs,
        _music_end_sec(total_duration_sec, scenes),
    )
    return anchored + floating


def _resolve_floating_music_cues(
    music_specs,
    music_end_sec: float,
) -> list[_ResolvedMusicCue]:
    if not music_specs:
        return []

    chronological = sorted(
        enumerate(music_specs),
        key=lambda item: (_music_sort_start_sec(item[1]), item[0]),
    )
    chronological_specs = [spec for _, spec in chronological]
    bed_specs = [ms for ms in chronological_specs if ms.role == "bed"]
    timed_specs = [ms for ms in chronological_specs if ms.role == "timed"]

    timed_cues = [
        cue for cue in (
            _resolve_timed_music_cue(ms, chronological_specs, music_end_sec)
            for ms in timed_specs
        )
        if cue.duration_sec is not None and cue.duration_sec > 0
    ]

    cues: list[_ResolvedMusicCue] = []
    for index, ms in enumerate(bed_specs):
        start_sec = _bed_music_start_sec(ms, timed_cues)
        next_bed_start = (
            _bed_music_start_sec(bed_specs[index + 1], timed_cues)
            if index + 1 < len(bed_specs)
            else music_end_sec
        )
        end_sec = min(next_bed_start, music_end_sec)
        blockers = [
            (cue.start_sec, cue.start_sec + float(cue.duration_sec or 0.0))
            for cue in timed_cues
        ]
        for segment_start, segment_end in _subtract_windows(start_sec, end_sec, blockers):
            cues.append(
                _ResolvedMusicCue(
                    spec=ms,
                    start_sec=segment_start,
                    duration_sec=round(segment_end - segment_start, 2),
                    mix=_mix_settings(ms.mix),
                    loop=True,
                )
            )

    cues.extend(timed_cues)
    return sorted(cues, key=lambda cue: (cue.start_sec, _music_role_sort(cue.spec.role)))


def _resolve_timed_music_cue(ms, chronological_specs, music_end_sec: float) -> _ResolvedMusicCue:
    start_sec = ms.start_sec or 0.0
    duration_sec = ms.duration_sec
    if duration_sec is None:
        capped_start_sec = min(start_sec, music_end_sec)
        later_starts = [
            _music_cue_start_sec(other)
            for other in chronological_specs
            if _music_cue_start_sec(other) > capped_start_sec
        ]
        duration_sec = round(min(later_starts, default=music_end_sec) - capped_start_sec, 2)
        start_sec = capped_start_sec
        duration_sec = min(duration_sec, max(0.0, music_end_sec - start_sec))
    duration_sec = round(float(duration_sec), 2)
    return _ResolvedMusicCue(
        spec=ms,
        start_sec=start_sec,
        duration_sec=duration_sec,
        mix=_mix_settings(ms.mix),
        loop=True,
    )


def _mix_settings(spec) -> AudioMixSettings:
    return AudioMixSettings(
        role=spec.role,
        base_gain_db=spec.base_gain_db,
        duck_under_voiceover=spec.duck_under_voiceover,
        ducked_gain_db=spec.ducked_gain_db,
        fade_in_sec=spec.fade_in_sec,
        fade_out_sec=spec.fade_out_sec,
        priority=spec.priority,
    )


def _music_end_sec(total_duration_sec: float, scenes: list[Scene]) -> float:
    if not scenes:
        return total_duration_sec
    final_scene = scenes[-1]
    if len(final_scene.visuals) < 2:
        return total_duration_sec
    final_shot_start = final_scene.start_sec + sum(
        float(clip.duration_sec or 0.0)
        for clip in final_scene.visuals[:-1]
    )
    return round(final_shot_start, 2) if final_shot_start > 0 else total_duration_sec


def _bed_music_start_sec(ms, timed_cues: list[_ResolvedMusicCue]) -> float:
    if ms.start_sec is not None:
        return ms.start_sec
    previous_timed = [
        cue for cue in timed_cues
        if cue.start_sec < _music_cue_start_sec(ms)
    ]
    if not previous_timed:
        return 0.0
    return max(cue.start_sec + float(cue.duration_sec or 0.0) for cue in previous_timed)


def _subtract_windows(
    start_sec: float,
    end_sec: float,
    blockers: list[tuple[float, float]],
) -> list[tuple[float, float]]:
    segments = [(round(start_sec, 2), round(end_sec, 2))]
    for block_start, block_end in sorted(blockers):
        next_segments: list[tuple[float, float]] = []
        for segment_start, segment_end in segments:
            if block_end <= segment_start or block_start >= segment_end:
                next_segments.append((segment_start, segment_end))
                continue
            if segment_start < block_start:
                next_segments.append((segment_start, min(block_start, segment_end)))
            if block_end < segment_end:
                next_segments.append((max(block_end, segment_start), segment_end))
        segments = next_segments
    return [
        (round(segment_start, 2), round(segment_end, 2))
        for segment_start, segment_end in segments
        if round(segment_end - segment_start, 2) > 0
    ]


def _music_sort_start_sec(ms) -> float:
    if ms.role == "bed" and ms.start_sec is None:
        return 0.0
    return _music_cue_start_sec(ms)


def _music_cue_start_sec(ms) -> float:
    return float(ms.start_sec or 0.0)


def _music_role_sort(role: str) -> int:
    return {"bed": 0, "timed": 1}.get(role, 2)


def _visual_clip_windows(scenes: list[Scene]) -> dict[str, tuple[float, float]]:
    windows: dict[str, tuple[float, float]] = {}
    for scene in scenes:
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


def _intro_outro(spec, base: Path, asset_root: Path) -> IntroOutro | None:
    if spec is None:
        return None
    return IntroOutro(
        visual_path=_resolve_asset(spec.visual, base=base, asset_root=asset_root),
        duration_sec=spec.duration_sec,
        voiceover_path=(
            _resolve_asset(spec.voiceover, base=base, asset_root=asset_root)
            if spec.voiceover else None
        ),
    )


def assemble_visual_timeline(
    manifest_path: Path,
    settings: Settings | None = None,
    status_cb=None,
) -> tuple[ManifestModel, Path, Path, OutputSettings, list[Scene], float]:
    """Assemble scenes and visual clip timing without resolving audio cues."""
    if settings is None:
        from obify.core.settings import load_settings  # local import avoids cycles
        settings = load_settings()

    manifest: ManifestModel = load_manifest(manifest_path)
    base = manifest_path.parent
    asset_root = _asset_root_for_manifest_base(base)
    cache_root = base / "cache"
    settings = replace(
        settings,
        whisper_cache_dir=cache_root / "whisper",
    )

    output = _output_settings(manifest.output)
    voiceover_alignments = load_voiceover_alignment_cache(base)

    scenes: list[Scene] = []
    cursor = 0.0
    if manifest.intro:
        cursor += manifest.intro.duration_sec

    for scene_spec in manifest.scenes:
        vo_path = (
            _voiceover_path(scene_spec.voiceover, base=base, asset_root=asset_root)
            if scene_spec.voiceover is not None
            else None
        )
        duration = probe_duration_sec(vo_path) if vo_path is not None else _scene_duration_without_voiceover(scene_spec)
        clips = _visual_clips(
            scene_spec,
            base=base,
            asset_root=asset_root,
            scene_duration=duration,
            voiceover_path=vo_path,
            voiceover_alignment=voiceover_alignments.get(scene_spec.id),
            settings=settings,
            default_ken_burns=output.default_ken_burns,
            prefer_depthflow_motion=manifest.generation.defaults.motion.provider == "depthflow",
            status_cb=status_cb,
        )
        scenes.append(Scene(
            id=scene_spec.id,
            start_sec=cursor,
            duration_sec=duration,
            voiceover_path=vo_path,
            visuals=clips,
            transition_in=scene_spec.transition_in,
            text_overlays=_text_overlays(scene_spec),
        ))
        cursor += duration

    total_duration_sec = cursor
    if manifest.outro:
        total_duration_sec += manifest.outro.duration_sec

    return manifest, base, asset_root, output, scenes, total_duration_sec


def assemble(
    manifest_path: Path,
    settings: Settings | None = None,
    status_cb=None,
) -> SceneList:
    """Load + validate manifest, resolve assets, probe VO durations,
    return a renderer-agnostic SceneList.

    ``settings`` is threaded down to inferred-timing readers (e.g. for the
    Whisper cache directory). When ``None``, defaults are loaded via
    ``load_settings()``.

    ``status_cb`` is an optional ``Callable[[str], None]`` invoked with stage
    labels at major boundaries (transcription, timing inference). The CLI uses
    it to surface what's happening inside a long-running build. When ``None``,
    no status emissions happen â€” keeps tests and library callers silent.
    """
    manifest, base, asset_root, output, scenes, total_duration_sec = assemble_visual_timeline(
        manifest_path,
        settings=settings,
        status_cb=status_cb,
    )
    intro = _intro_outro(manifest.intro, base=base, asset_root=asset_root)
    outro = _intro_outro(manifest.outro, base=base, asset_root=asset_root)

    return SceneList(
        title=manifest.title,
        slug=manifest.slug,
        output=output,
        scenes=scenes,
        audio=_audio(
            manifest.audio,
            base=base,
            asset_root=asset_root,
            total_duration_sec=total_duration_sec,
            scenes=scenes,
        ),
        intro=intro,
        outro=outro,
    )


def assemble_scene(
    manifest_path: Path,
    scene_id: str,
    settings: Settings | None = None,
    status_cb=None,
) -> SceneList:
    """Assemble one production scene without resolving unrelated scene assets."""

    from obify.core.scene_scope import scope_scene_list

    if settings is None:
        from obify.core.settings import load_settings

        settings = load_settings()
    manifest = load_manifest(manifest_path)
    base = manifest_path.parent
    asset_root = _asset_root_for_manifest_base(base)
    output = _output_settings(manifest.output)
    settings = replace(settings, whisper_cache_dir=base / "cache" / "whisper")
    voiceover_alignments = load_voiceover_alignment_cache(base)
    voiceover_timings = load_voiceover_timing_cache(base)
    scenes: list[Scene] = []
    cursor = float(manifest.intro.duration_sec) if manifest.intro else 0.0
    found = False

    for scene_spec in manifest.scenes:
        selected = scene_spec.id == scene_id
        vo_path = (
            _voiceover_path(scene_spec.voiceover, base=base, asset_root=asset_root)
            if selected and scene_spec.voiceover is not None
            else None
        )
        duration = _scoped_scene_duration(
            scene_spec,
            vo_path,
            voiceover_timings,
            prefer_probe=selected,
        )
        if selected:
            found = True
            clips = _visual_clips(
                scene_spec,
                base=base,
                asset_root=asset_root,
                scene_duration=duration,
                voiceover_path=vo_path,
                voiceover_alignment=voiceover_alignments.get(scene_spec.id),
                settings=settings,
                default_ken_burns=output.default_ken_burns,
                prefer_depthflow_motion=manifest.generation.defaults.motion.provider == "depthflow",
                status_cb=status_cb,
            )
            voiceover_path = vo_path
            text_overlays = _text_overlays(scene_spec)
        else:
            clips = _placeholder_visual_clips(
                scene_spec,
                base=base,
                scene_duration=duration,
            )
            voiceover_path = None
            text_overlays = []
        scenes.append(
            Scene(
                id=scene_spec.id,
                start_sec=cursor,
                duration_sec=duration,
                voiceover_path=voiceover_path,
                visuals=clips,
                transition_in=scene_spec.transition_in,
                text_overlays=text_overlays,
            )
        )
        cursor += duration

    if not found:
        raise AssemblerError(f"unknown scene id: {scene_id!r}")
    total_duration_sec = cursor + (float(manifest.outro.duration_sec) if manifest.outro else 0.0)
    selected_scene = next(scene for scene in scenes if scene.id == scene_id)
    return scope_scene_list(
        SceneList(
            title=manifest.title,
            slug=manifest.slug,
            output=output,
            scenes=scenes,
            audio=_audio(
                manifest.audio,
                base=base,
                asset_root=asset_root,
                total_duration_sec=total_duration_sec,
                scenes=scenes,
                window=(
                    selected_scene.start_sec,
                    selected_scene.start_sec + selected_scene.duration_sec,
                ),
            ),
            intro=None,
            outro=None,
        ),
        scene_id,
    )


def _scoped_scene_duration(
    scene_spec,
    vo_path: Path | None,
    voiceover_timings: dict[str, float],
    *,
    prefer_probe: bool,
) -> float:
    if prefer_probe and vo_path is not None and vo_path.exists():
        return probe_duration_sec(vo_path)
    cached = voiceover_timings.get(scene_spec.id)
    if cached is not None:
        return float(cached)
    if vo_path is not None and vo_path.exists():
        return probe_duration_sec(vo_path)
    if scene_spec.duration_sec is not None:
        return float(scene_spec.duration_sec)
    clip_durations = [clip.duration_sec for clip in scene_spec.visuals]
    if clip_durations and all(duration is not None for duration in clip_durations):
        return sum(float(duration) for duration in clip_durations)
    raise AssemblerError(
        f"scene {scene_spec.id!r}: scoped build needs voiceover output or a duration hint"
    )


def _placeholder_visual_clips(
    scene_spec,
    *,
    base: Path,
    scene_duration: float,
) -> list[VisualClip]:
    durations = _placeholder_visual_durations(scene_spec.visuals, scene_duration)
    return [
        VisualClip(
            id=_visual_clip_id(scene_spec.id, index, clip),
            visual=StillVisual(path=base / "__scope_placeholder__.png"),
            duration_sec=duration,
        )
        for index, (clip, duration) in enumerate(zip(scene_spec.visuals, durations), start=1)
    ]


def _placeholder_visual_durations(raw_clips, scene_duration: float) -> list[float]:
    explicit = [getattr(clip, "duration_sec", None) for clip in raw_clips]
    if explicit and all(duration is not None for duration in explicit):
        total = sum(float(duration) for duration in explicit)
        scale = scene_duration / total if total > 0 else 1.0
        return [round(float(duration) * scale, 6) for duration in explicit]
    if any(duration is not None for duration in explicit):
        total = sum(float(duration or 0.0) for duration in explicit)
        missing = sum(1 for duration in explicit if duration is None)
        fill = max(0.0, scene_duration - total) / missing if missing else 0.0
        return [float(duration) if duration is not None else fill for duration in explicit]
    return _distribute_durations(raw_clips, scene_duration)


def _scene_duration_without_voiceover(scene_spec) -> float:
    if scene_spec.duration_sec is not None:
        return scene_spec.duration_sec
    raise AssemblerError(
        f"scene {scene_spec.id!r}: scenes without voiceover require duration_sec"
    )
