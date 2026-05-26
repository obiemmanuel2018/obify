from pathlib import Path
from dataclasses import replace

from obify.core.asset_resolver import resolve_asset
from obify.core.duration import probe_duration_sec
from obify.core.manifest import (
    ManifestModel,
    GeneratedMotionVisualClipSpec,
    GeneratedMotionVisualSpec,
    GeneratedStillVisualClipSpec,
    GeneratedVoiceoverSpec,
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
    SoundEffectSettings,
    StillVisual,
    TextOverlay,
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
from obify.generation.timing import load_voiceover_alignment_cache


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
        ken_burns_quality=spec.ken_burns_quality,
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
) -> Visual:
    if isinstance(spec, (StillVisualSpec, StillVisualClipSpec)):
        abs_path = _resolve_asset(spec.path, base=base, asset_root=asset_root)
        kb = spec.ken_burns if spec.ken_burns is not None else default_ken_burns
        return StillVisual(path=abs_path, ken_burns=kb, fit=spec.fit)
    if isinstance(spec, GeneratedStillVisualClipSpec):
        abs_path = _resolve_asset(spec.output, base=base, asset_root=asset_root)
        kb = spec.ken_burns if spec.ken_burns is not None else default_ken_burns
        return StillVisual(path=abs_path, ken_burns=kb, fit=spec.fit)
    if isinstance(spec, (MotionVisualSpec, MotionVisualClipSpec)):
        abs_path = _resolve_asset(spec.path, base=base, asset_root=asset_root)
        return MotionVisual(path=abs_path, fit=spec.fit)
    if isinstance(spec, (GeneratedMotionVisualSpec, GeneratedMotionVisualClipSpec)):
        abs_path = _resolve_asset(spec.output, base=base, asset_root=asset_root)
        return MotionVisual(path=abs_path, fit=spec.fit)
    raise TypeError(f"unknown visual spec: {spec!r}")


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
    """Return per-visual durations whose sum equals ``scene_duration``.

    When every clip has an explicit ``duration_sec``, the durations are
    scaled proportionally so they sum to ``scene_duration`` exactly —
    preserving the relative rhythm the producer intended (short-short-
    long stays short-short-long) while absorbing any sum mismatch with
    the voiceover.

    When some clips have ``duration_sec=None``, the explicit ones keep
    their declared duration and the implicit ones split the remaining
    time equally. If the explicit sum already exceeds the scene, the
    explicit ones are scaled down proportionally and the implicit ones
    get zero (the producer over-specified; we fit what we can).
    """
    explicit_total = sum(
        vc.duration_sec for vc in raw_clips if vc.duration_sec is not None
    )
    implicit_count = sum(1 for vc in raw_clips if vc.duration_sec is None)

    if implicit_count == 0:
        if explicit_total <= 0:
            return [scene_duration / len(raw_clips)] * len(raw_clips)
        scale = scene_duration / explicit_total
        return [vc.duration_sec * scale for vc in raw_clips]

    if explicit_total > scene_duration and explicit_total > 0:
        scale = scene_duration / explicit_total
        return [
            (vc.duration_sec * scale) if vc.duration_sec is not None else 0.0
            for vc in raw_clips
        ]

    remaining = scene_duration - explicit_total
    implicit_dur = remaining / implicit_count
    return [
        vc.duration_sec if vc.duration_sec is not None else implicit_dur
        for vc in raw_clips
    ]


def _apply_duration_overrides(durations: list[float], raw_clips) -> list[float]:
    """Apply explicit duration_sec overrides while preserving the original total.

    Inferred durations sum to scene_duration. When the producer pins specific
    clips with explicit durations, the implicit slots are rescaled so the
    overall total still matches the voiceover. Without this rescale, explicit
    overrides silently shift the visual track relative to the audio.
    """
    durations = list(durations)
    target_total = sum(durations)
    implicit_indices = [i for i, vc in enumerate(raw_clips) if vc.duration_sec is None]

    explicit_total = 0.0
    for i, vc_spec in enumerate(raw_clips):
        if vc_spec.duration_sec is not None:
            durations[i] = vc_spec.duration_sec
            explicit_total += vc_spec.duration_sec

    if not implicit_indices:
        return durations

    remaining = target_total - explicit_total
    if remaining <= 0:
        for i in implicit_indices:
            durations[i] = 0.0
        return durations

    implicit_total = sum(durations[i] for i in implicit_indices)
    if implicit_total <= 0:
        per = remaining / len(implicit_indices)
        for i in implicit_indices:
            durations[i] = per
        return durations

    scale = remaining / implicit_total
    for i in implicit_indices:
        durations[i] *= scale
    return durations


def _visual_clips(
    scene_spec,
    base: Path,
    asset_root: Path,
    scene_duration: float,
    voiceover_path: Path | None = None,
    voiceover_alignment=None,
    settings: Settings | None = None,
    default_ken_burns=None,
    status_cb=None,
) -> list[VisualClip]:
    """Convert a list of VisualClipSpec (already normalised by the manifest layer)
    into VisualClip domain objects, distributing duration across implicit clips.

    Explicit durations are used as written. In multi-visual scenes with any
    missing duration, Obify infers timing from Whisper sentence boundaries
    and then reapplies any explicit per-clip duration overrides.
    """
    raw_clips = scene_spec.visuals  # always a list after manifest normalisation
    needs_inferred_timing = any(vc.duration_sec is None for vc in raw_clips)
    if needs_inferred_timing and len(raw_clips) > 1:
        if voiceover_path is None:
            raise AssemblerError(
                f"scene {scene_spec.id!r}: inferred timing requires a voiceover path"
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
                len(raw_clips), transcription, scene_duration
            )
        durations = _apply_duration_overrides(durations, raw_clips)

        return [
            VisualClip(
                visual=_visual(
                    vc,
                    base=base,
                    asset_root=asset_root,
                    default_ken_burns=default_ken_burns,
                ),
                duration_sec=d,
            )
            for vc, d in zip(raw_clips, durations)
        ]

    durations = _distribute_durations(raw_clips, scene_duration)
    return [
        VisualClip(
            visual=_visual(
                vc,
                base=base,
                asset_root=asset_root,
                default_ken_burns=default_ken_burns,
            ),
            duration_sec=d,
        )
        for vc, d in zip(raw_clips, durations)
    ]


def _audio(
    spec,
    base: Path,
    asset_root: Path,
    total_duration_sec: float,
    scenes: list[Scene],
) -> AudioSettings:
    scene_map = {scene.id: scene for scene in scenes}
    music: list[MusicSettings] = []
    for ms in spec.music:
        if ms.duration_sec is None:
            raise ValueError(
                f"music cue {ms.path!r} with role {ms.role!r} did not resolve duration_sec"
            )
        path = _resolve_asset(ms.path, base=base, asset_root=asset_root)
        start_sec = ms.start_sec
        duration_sec = ms.duration_sec
        timing_source = None
        if ms.scene_id and ms.role == "timed":
            anchored_scene = scene_map.get(ms.scene_id)
            if anchored_scene is None:
                raise ValueError(f"music cue {ms.path!r} references unknown scene_id {ms.scene_id!r}")
            start_sec = anchored_scene.start_sec
            duration_sec = anchored_scene.duration_sec
            timing_source = "measured_voiceover"
        music.append(MusicSettings(
            path=path,
            volume_db=ms.volume_db,
            scene_id=ms.scene_id,
            timing_source=timing_source,
            loop=ms.loop,
            start_sec=start_sec,
            duration_sec=duration_sec,
        ))
    sound_effects: list[SoundEffectSettings] = []
    for effect in spec.sound_effects:
        if effect.duration_sec is None:
            raise ValueError(
                f"sound effect {effect.path!r} did not resolve duration_sec"
            )
        path = _resolve_asset(effect.path, base=base, asset_root=asset_root)
        start_sec = effect.start_sec
        duration_sec = effect.duration_sec
        timing_source = None
        if effect.scene_id:
            anchored_scene = scene_map.get(effect.scene_id)
            if anchored_scene is None:
                raise ValueError(
                    f"sound effect {effect.path!r} references unknown scene_id {effect.scene_id!r}"
                )
            start_sec = anchored_scene.start_sec
            duration_sec = anchored_scene.duration_sec
            timing_source = "measured_voiceover"
        sound_effects.append(SoundEffectSettings(
            path=path,
            volume_db=effect.volume_db,
            scene_id=effect.scene_id,
            timing_source=timing_source,
            loop=effect.loop,
            start_sec=start_sec,
            duration_sec=duration_sec,
        ))
    cleanup = VoiceoverCleanupSettings(
        enabled=spec.voiceover_cleanup.enabled,
        highpass_hz=spec.voiceover_cleanup.highpass_hz,
        noise_floor_db=spec.voiceover_cleanup.noise_floor_db,
    )
    return AudioSettings(
        music=music,
        sound_effects=sound_effects,
        voiceover_gain_db=spec.voiceover_gain_db,
        voiceover_cleanup=cleanup,
    )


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

    intro = _intro_outro(manifest.intro, base=base, asset_root=asset_root)
    outro = _intro_outro(manifest.outro, base=base, asset_root=asset_root)
    total_duration_sec = cursor
    if outro:
        total_duration_sec += outro.duration_sec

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


def _scene_duration_without_voiceover(scene_spec) -> float:
    durations = [clip.duration_sec for clip in scene_spec.visuals]
    if any(duration is None for duration in durations):
        raise AssemblerError(
            f"scene {scene_spec.id!r}: visuals without voiceover must declare duration_sec"
        )
    total = round(sum(float(duration or 0.0) for duration in durations), 2)
    if total <= 0:
        raise AssemblerError(
            f"scene {scene_spec.id!r}: visuals without voiceover must have positive duration"
        )
    return total
