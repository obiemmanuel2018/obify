from pathlib import Path
from dataclasses import replace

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
    TextOverlay,
    Visual,
    VisualClip,
)
from obify.core.pace import get_pace_strategy, UnknownPaceError
from obify.core.settings import Settings
from obify.core.transcription import transcribe  # Whisper itself is lazy-loaded inside transcription.py


class AssemblerError(RuntimeError):
    """Raised when the assembler cannot build a scene."""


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
    )


def _visual(spec, base: Path, ken_burns_override=None, default_ken_burns=None) -> Visual:
    abs_path = resolve_asset(spec.path, base=base)
    if isinstance(spec, (StillVisualSpec, StillVisualClipSpec)):
        kb = ken_burns_override if ken_burns_override is not None else spec.ken_burns
        if kb is None:
            kb = default_ken_burns
        return StillVisual(path=abs_path, ken_burns=kb, fit=spec.fit)
    if isinstance(spec, (MotionVisualSpec, MotionVisualClipSpec)):
        return MotionVisual(path=abs_path, fit=spec.fit)
    raise TypeError(f"unknown visual spec: {spec!r}")


def _resolve_ken_burns(spec, suggestion):
    """Explicit ken_burns in the manifest wins; otherwise use the agent's
    suggestion. Motion clips never receive a ken_burns."""
    if not isinstance(spec, StillVisualClipSpec):
        return None
    if spec.ken_burns is not None:
        return spec.ken_burns
    return suggestion


def _text_overlay(spec) -> TextOverlay:
    return TextOverlay(
        text=spec.text,
        start_sec=spec.start_sec,
        duration_sec=spec.duration_sec,
        kind=spec.kind,
        position=spec.position,
    )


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


def _should_default_to_sentence_pace(raw_clips, explicit_pace) -> bool:
    return (
        explicit_pace is None
        and len(raw_clips) > 1
        and all(vc.duration_sec is None for vc in raw_clips)
    )


def _apply_duration_overrides(durations: list[float], raw_clips) -> list[float]:
    durations = list(durations)
    for i, vc_spec in enumerate(raw_clips):
        if vc_spec.duration_sec is not None:
            durations[i] = vc_spec.duration_sec
    return durations


def _spec_to_scene(scene_spec, *, base: Path, voiceover_path: Path,
                    scene_duration: float) -> Scene:
    """Build a Scene-shaped object suitable for passing to a pace strategy.

    Pace strategies accept a Scene; we materialise one from the SceneSpec
    *before* final durations are known. The returned Scene carries the
    spec-level ``duration_sec`` on each clip (which may be ``None``) —
    strategies should rely on the descriptions/paths and the
    ``scene_duration`` argument, not on per-clip durations from this
    transient object.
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
                description=getattr(vc, "description", None),
            )
            for vc in scene_spec.visuals
        ],
        transition_in=scene_spec.transition_in,
        pace=scene_spec.pace,
        text_overlays=_text_overlays(scene_spec),
    )


def _visual_clips(
    scene_spec,
    base: Path,
    scene_duration: float,
    voiceover_path: Path | None = None,
    settings: Settings | None = None,
    default_ken_burns=None,
    status_cb=None,
) -> list[VisualClip]:
    """Convert a list of VisualClipSpec (already normalised by the manifest layer)
    into VisualClip domain objects, distributing duration across implicit clips.

    Dispatch order (first match wins):
      1. ``scene_spec.pace`` is set → look up the named pace strategy and use
         it to compute clip durations from the voiceover transcript.
      2. Otherwise → use ``_distribute_durations`` (equal split of remainder).
    """
    raw_clips = scene_spec.visuals  # always a list after manifest normalisation
    effective_pace = scene_spec.pace
    if _should_default_to_sentence_pace(raw_clips, scene_spec.pace):
        effective_pace = "sentences"

    if effective_pace is not None:
        if voiceover_path is None:
            raise AssemblerError(
                f"scene {scene_spec.id!r}: pace requires a voiceover path"
            )
        try:
            strategy = get_pace_strategy(effective_pace)
        except UnknownPaceError as exc:
            raise AssemblerError(
                f"scene {scene_spec.id!r}: {exc}"
            ) from exc

        if status_cb:
            status_cb(f"transcribing {scene_spec.id}")
        transcription = transcribe(
            voiceover_path,
            cache_dir=getattr(settings, "whisper_cache_dir", None),
        )
        scene_for_strategy = _spec_to_scene(
            scene_spec,
            base=base,
            voiceover_path=voiceover_path,
            scene_duration=scene_duration,
        )
        if status_cb:
            status_cb(f"aligning {scene_spec.id} with pace: {effective_pace}")
        try:
            result = strategy(
                scene_for_strategy, transcription, scene_duration, settings,
            )
        except Exception as exc:
            if effective_pace != "agent":
                raise
            if status_cb:
                status_cb(
                    f"pace: agent failed for {scene_spec.id}; falling back to sentences"
                )
            try:
                fallback_strategy = get_pace_strategy("sentences")
            except UnknownPaceError as fallback_exc:
                raise AssemblerError(
                    f"scene {scene_spec.id!r}: agent pace failed ({exc}); "
                    "sentence fallback is unavailable"
                ) from fallback_exc
            result = fallback_strategy(
                scene_for_strategy, transcription, scene_duration, settings,
            )
        durations = _apply_duration_overrides(list(result.durations), raw_clips)
        suggested_kb = result.ken_burns

        return [
            VisualClip(
                visual=_visual(
                    vc,
                    base=base,
                    ken_burns_override=_resolve_ken_burns(
                        vc, suggested_kb[i] if suggested_kb else None
                    ),
                    default_ken_burns=default_ken_burns,
                ),
                duration_sec=d,
                description=getattr(vc, "description", None),
            )
            for i, (vc, d) in enumerate(zip(raw_clips, durations))
        ]

    try:
        durations = _distribute_durations(raw_clips, scene_duration)
    except ValueError as exc:
        raise ValueError(
            f"Scene '{scene_spec.id}': {exc}"
        ) from exc

    return [
        VisualClip(
            visual=_visual(vc, base=base, default_ken_burns=default_ken_burns),
            duration_sec=d,
        )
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
            duration_sec=ms.duration_sec,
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


def assemble(
    manifest_path: Path,
    settings: Settings | None = None,
    status_cb=None,
) -> SceneList:
    """Load + validate manifest, resolve assets, probe VO durations,
    return a renderer-agnostic SceneList.

    ``settings`` is threaded down to pace strategies that need it (e.g. the
    agent strategy reads ``settings.agent.api_key``). When ``None``, defaults
    are loaded via ``load_settings()``.

    ``status_cb`` is an optional ``Callable[[str], None]`` invoked with stage
    labels at major boundaries (transcription, pace alignment). The CLI uses
    it to surface what's happening inside a long-running build. When ``None``,
    no status emissions happen — keeps tests and library callers silent.
    """
    if settings is None:
        from obify.core.settings import load_settings  # local import avoids cycles
        settings = load_settings()

    manifest: ManifestModel = load_manifest(manifest_path)
    base = manifest_path.parent
    cache_root = base / "cache"
    settings = replace(
        settings,
        whisper_cache_dir=cache_root / "whisper",
        agent_cache_dir=cache_root / "agent",
    )
    output = _output_settings(manifest.output)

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
            default_ken_burns=output.default_ken_burns,
            status_cb=status_cb,
        )
        scenes.append(Scene(
            id=scene_spec.id,
            start_sec=cursor,
            duration_sec=duration,
            voiceover_path=vo_path,
            visuals=clips,
            transition_in=scene_spec.transition_in,
            pace=scene_spec.pace,
            text_overlays=_text_overlays(scene_spec),
        ))
        cursor += duration

    return SceneList(
        title=manifest.title,
        slug=manifest.slug,
        output=output,
        scenes=scenes,
        audio=_audio(manifest.audio, base=base),
        intro=_intro_outro(manifest.intro, base=base),
        outro=_intro_outro(manifest.outro, base=base),
    )
