from pathlib import Path

from obify.core.asset_resolver import resolve_asset
from obify.core.duration import probe_duration_sec
from obify.core.manifest import (
    ManifestModel,
    StillVisualSpec,
    MotionVisualSpec,
    StillVisualClipSpec,
    MotionVisualClipSpec,
    load_manifest,
)
from obify.core.models import (
    AudioSettings,
    IntroOutro,
    MotionVisual,
    MusicSettings,
    OutputSettings,
    Scene,
    SceneList,
    StillVisual,
    Visual,
    VisualClip,
)
from obify.core.pace import get_pace_strategy, UnknownPaceError
from obify.core.settings import Settings
from obify.core.transcription import transcribe  # Whisper itself is lazy-loaded inside transcription.py
from obify.core.cue_align import find_cue, CueNotFoundError


class AssemblerError(RuntimeError):
    """Raised when the assembler cannot resolve cues or build a scene."""


def _output_settings(spec) -> OutputSettings:
    w_str, h_str = spec.resolution.split("x")
    return OutputSettings(
        width=int(w_str),
        height=int(h_str),
        framerate=spec.framerate,
        codec=spec.codec,
    )


def _visual(spec, base: Path) -> Visual:
    abs_path = resolve_asset(spec.path, base=base)
    if isinstance(spec, (StillVisualSpec, StillVisualClipSpec)):
        return StillVisual(path=abs_path, ken_burns=spec.ken_burns)
    if isinstance(spec, (MotionVisualSpec, MotionVisualClipSpec)):
        return MotionVisual(path=abs_path, fit=spec.fit)
    raise TypeError(f"unknown visual spec: {spec!r}")


def _distribute_durations(raw_clips, scene_duration: float) -> list[float]:
    """Return a duration for each clip using the legacy implicit-fill logic.

    All clips with ``duration_sec=None`` share the remaining time equally.
    Raises ``ValueError`` if explicit durations exceed *scene_duration*.
    """
    explicit_total = sum(
        vc.duration_sec for vc in raw_clips if vc.duration_sec is not None
    )
    if explicit_total > scene_duration + 1e-9:
        raise ValueError(
            f"sum of explicit visual durations ({explicit_total:.3f}s) "
            f"exceeds scene duration ({scene_duration:.3f}s)."
        )
    implicit_count = sum(1 for vc in raw_clips if vc.duration_sec is None)
    remaining = scene_duration - explicit_total
    implicit_dur = remaining / implicit_count if implicit_count > 0 else 0.0
    return [
        vc.duration_sec if vc.duration_sec is not None else implicit_dur
        for vc in raw_clips
    ]


def _compute_cued_durations(
    raw_clips,
    scene_duration: float,
    voiceover_path: Path,
    scene_id: str,
) -> list[float]:
    """Resolve cue timestamps via Whisper and compute clip durations.

    Algorithm
    ---------
    Each cued clip acts as a **start anchor** — its index and resolved
    timestamp delimit an interval of the scene timeline.  Implicit and
    explicit clips within each interval share that interval's time.

    Given anchors derived from cued clips (plus an implicit anchor at the
    scene end), the scene timeline is partitioned into intervals::

        [anchor_0_start, anchor_1_start), [anchor_1_start, anchor_2_start), ...

    Within each interval, the clips are distributed evenly unless a clip
    carries an explicit ``duration_sec``, in which case that value is used
    directly.  All clips in the interval (including the cued clip that opens
    it) share the interval time evenly before explicit-duration overrides are
    applied.

    The rule for mixed cued + implicit clips
    ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    Cued clip at index *i* opens an interval ``[t_cue_i, t_next_anchor)``.
    Every clip between index *i* (inclusive) and the next cued clip's index
    (exclusive) shares that interval evenly.  Explicit ``duration_sec`` values
    override the share for individual clips *after* the equal split is computed.
    """
    transcription = transcribe(voiceover_path)

    # Build anchor list: (clip_index, anchor_time_sec) for each cued clip.
    # Anchors represent the start of an interval.  We also add a sentinel
    # anchor at (len(clips), scene_duration) to close the final interval.
    #
    # Critical: each cue search is constrained to start AT OR AFTER the
    # previous cue's timestamp. Without this, a generic cue like
    # "Hebrew women" (which appears multiple times in a scene's VO) always
    # matches the first occurrence even if it's earlier than the previous
    # cue, breaking monotonicity and producing wildly wrong durations.
    anchors: list[tuple[int, float]] = []
    last_cue_time = 0.0
    for i, vc in enumerate(raw_clips):
        if vc.cue is not None:
            try:
                t = find_cue(transcription, vc.cue, after_sec=last_cue_time)
            except CueNotFoundError as exc:
                raise AssemblerError(
                    f"scene {scene_id!r}: cue {vc.cue!r} not found in voiceover"
                    f" (searching at/after {last_cue_time:.2f}s)"
                ) from exc
            anchors.append((i, t))
            last_cue_time = t

    # If the very first clip has no cue, open with an implicit anchor at t=0
    # so the interval before the first real cue is also covered.
    if not anchors or anchors[0][0] != 0:
        anchors.insert(0, (0, 0.0))

    # Sentinel: marks the end of the last interval
    anchors.append((len(raw_clips), scene_duration))

    # Distribute durations within each pair of consecutive anchors
    durations = [0.0] * len(raw_clips)
    for j in range(len(anchors) - 1):
        start_idx, start_t = anchors[j]
        end_idx, end_t = anchors[j + 1]
        n_clips = end_idx - start_idx
        if n_clips == 0:
            continue
        per_clip = (end_t - start_t) / n_clips
        for k in range(start_idx, end_idx):
            durations[k] = per_clip

    # Override with any explicit duration_sec values
    for i, vc in enumerate(raw_clips):
        if vc.duration_sec is not None:
            durations[i] = vc.duration_sec

    return durations


def _spec_to_scene(scene_spec, *, base: Path, voiceover_path: Path,
                    scene_duration: float) -> Scene:
    """Build a Scene-shaped object suitable for passing to a pace strategy.

    Pace strategies accept a Scene; we materialise one from the SceneSpec
    *before* final durations are known. The returned Scene carries
    ``duration_sec=None`` on each clip — strategies should rely on the
    descriptions/paths/cues and the ``scene_duration`` argument, not on
    per-clip durations from this transient object.
    """
    return Scene(
        id=scene_spec.id,
        start_sec=0.0,
        duration_sec=scene_duration,
        voiceover_path=voiceover_path,
        visuals=[
            VisualClip(
                visual=_visual(vc, base=base),
                duration_sec=vc.duration_sec,
                cue=vc.cue,
                description=getattr(vc, "description", None),
            )
            for vc in scene_spec.visuals
        ],
        transition_in=scene_spec.transition_in,
        pace=scene_spec.pace,
    )


def _visual_clips(
    scene_spec,
    base: Path,
    scene_duration: float,
    voiceover_path: Path | None = None,
    settings: Settings | None = None,
) -> list[VisualClip]:
    """Convert a list of VisualClipSpec (already normalised by the manifest layer)
    into VisualClip domain objects, distributing duration across implicit clips.

    Dispatch order (first match wins):
      1. ``scene_spec.pace`` is set → look up the named pace strategy and use
         it to compute clip durations from the voiceover transcript.
      2. Any clip carries a ``cue`` string → resolve cue timestamps via Whisper
         and compute durations from cue spacing (legacy path; removed in Task 7).
      3. Otherwise → use ``_distribute_durations`` (equal split of remainder).
    """
    raw_clips = scene_spec.visuals  # always a list after manifest normalisation

    if scene_spec.pace is not None:
        if voiceover_path is None:
            raise AssemblerError(
                f"scene {scene_spec.id!r}: pace requires a voiceover path"
            )
        try:
            strategy = get_pace_strategy(scene_spec.pace)
        except UnknownPaceError as exc:
            raise AssemblerError(
                f"scene {scene_spec.id!r}: {exc}"
            ) from exc

        transcription = transcribe(voiceover_path)
        scene_for_strategy = _spec_to_scene(
            scene_spec,
            base=base,
            voiceover_path=voiceover_path,
            scene_duration=scene_duration,
        )
        durations = list(strategy(
            scene_for_strategy, transcription, scene_duration, settings,
        ))

        # Per-clip duration_sec overrides the strategy's value
        for i, vc_spec in enumerate(raw_clips):
            if vc_spec.duration_sec is not None:
                durations[i] = vc_spec.duration_sec

        return [
            VisualClip(
                visual=_visual(vc, base=base),
                duration_sec=d,
                cue=vc.cue,
                description=getattr(vc, "description", None),
            )
            for vc, d in zip(raw_clips, durations)
        ]

    has_cues = any(vc.cue is not None for vc in raw_clips)

    if has_cues:
        if voiceover_path is None:
            raise AssemblerError(
                f"scene {scene_spec.id!r}: cues require a voiceover path"
            )
        durations = _compute_cued_durations(
            raw_clips,
            scene_duration=scene_duration,
            voiceover_path=voiceover_path,
            scene_id=scene_spec.id,
        )
    else:
        try:
            durations = _distribute_durations(raw_clips, scene_duration)
        except ValueError as exc:
            raise ValueError(
                f"Scene '{scene_spec.id}': {exc}"
            ) from exc

    return [
        VisualClip(visual=_visual(vc, base=base), duration_sec=d, cue=vc.cue)
        for vc, d in zip(raw_clips, durations)
    ]


def _audio(spec, base: Path) -> AudioSettings:
    music: list[MusicSettings] = []
    for ms in spec.music:
        music.append(MusicSettings(
            path=resolve_asset(ms.path, base=base),
            volume_db=ms.volume_db,
            fade_in_sec=ms.fade_in_sec,
            fade_out_sec=ms.fade_out_sec,
            start_sec=ms.start_sec,
        ))
    return AudioSettings(music=music, voiceover_gain_db=spec.voiceover_gain_db)


def _intro_outro(spec, base: Path) -> IntroOutro | None:
    if spec is None:
        return None
    return IntroOutro(
        visual_path=resolve_asset(spec.visual, base=base),
        duration_sec=spec.duration_sec,
        voiceover_path=resolve_asset(spec.voiceover, base=base) if spec.voiceover else None,
    )


def assemble(manifest_path: Path, settings: Settings | None = None) -> SceneList:
    """Load + validate manifest, resolve assets, probe VO durations,
    return a renderer-agnostic SceneList.

    ``settings`` is threaded down to pace strategies that need it (e.g. the
    agent strategy reads ``settings.agent.api_key``). When ``None``, defaults
    are loaded via ``load_settings()``.
    """
    if settings is None:
        from obify.core.settings import load_settings  # local import avoids cycles
        settings = load_settings()

    manifest: ManifestModel = load_manifest(manifest_path)
    base = manifest_path.parent

    scenes: list[Scene] = []
    cursor = 0.0
    if manifest.intro:
        cursor += manifest.intro.duration_sec

    for scene_spec in manifest.scenes:
        vo_path = resolve_asset(scene_spec.voiceover, base=base)
        duration = probe_duration_sec(vo_path)
        clips = _visual_clips(
            scene_spec,
            base=base,
            scene_duration=duration,
            voiceover_path=vo_path,
            settings=settings,
        )
        scenes.append(Scene(
            id=scene_spec.id,
            start_sec=cursor,
            duration_sec=duration,
            voiceover_path=vo_path,
            visuals=clips,
            transition_in=scene_spec.transition_in,
            pace=scene_spec.pace,
        ))
        cursor += duration

    return SceneList(
        title=manifest.title,
        slug=manifest.slug,
        output=_output_settings(manifest.output),
        scenes=scenes,
        audio=_audio(manifest.audio, base=base),
        intro=_intro_outro(manifest.intro, base=base),
        outro=_intro_outro(manifest.outro, base=base),
    )
