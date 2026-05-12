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
    VoiceoverCleanupSettings,
)
from obify.core.sentence_timing import infer_visual_durations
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
        ken_burns_quality=spec.ken_burns_quality,
    )


def _asset_root_for_manifest_base(base: Path) -> Path:
    """Return the trusted asset root for a manifest directory.

    Channel videos live at `<channel>/videos/<slug>`. Those manifests may
    reference shared channel assets such as `../../brand/ident-card.png`.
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
    abs_path = _resolve_asset(spec.path, base=base, asset_root=asset_root)
    if isinstance(spec, (StillVisualSpec, StillVisualClipSpec)):
        kb = spec.ken_burns if spec.ken_burns is not None else default_ken_burns
        return StillVisual(path=abs_path, ken_burns=kb, fit=spec.fit)
    if isinstance(spec, (MotionVisualSpec, MotionVisualClipSpec)):
        return MotionVisual(path=abs_path, fit=spec.fit)
    raise TypeError(f"unknown visual spec: {spec!r}")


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


_DURATION_TOLERANCE_SEC = 0.05


def _distribute_durations(raw_clips, scene_duration: float) -> list[float]:
    """Return a duration for each clip using the legacy implicit-fill logic.

    All clips with ``duration_sec=None`` share the remaining time equally.
    Explicit-only scenes that overshoot the voiceover by less than
    ``_DURATION_TOLERANCE_SEC`` get the last visual trimmed silently so
    the sum matches exactly — this absorbs sub-50ms rounding noise from
    ffprobe and the manifest agent. Overshoots beyond the tolerance
    raise ``ValueError``.
    """
    explicit_durations = [
        vc.duration_sec for vc in raw_clips if vc.duration_sec is not None
    ]
    explicit_total = sum(explicit_durations)
    overshoot = explicit_total - scene_duration
    if overshoot > _DURATION_TOLERANCE_SEC:
        raise ValueError(
            f"sum of explicit visual durations ({explicit_total:.3f}s) "
            f"exceeds scene duration ({scene_duration:.3f}s) by "
            f"{overshoot:.3f}s (tolerance {_DURATION_TOLERANCE_SEC:.2f}s)."
        )
    implicit_count = sum(1 for vc in raw_clips if vc.duration_sec is None)
    if implicit_count == 0 and overshoot > 0:
        # All explicit + small overshoot: trim the last visual to fit.
        durations = [vc.duration_sec for vc in raw_clips]
        durations[-1] -= overshoot
        return durations
    remaining = scene_duration - explicit_total
    implicit_dur = remaining / implicit_count if implicit_count > 0 else 0.0
    return [
        vc.duration_sec if vc.duration_sec is not None else implicit_dur
        for vc in raw_clips
    ]


def _apply_duration_overrides(durations: list[float], raw_clips) -> list[float]:
    durations = list(durations)
    for i, vc_spec in enumerate(raw_clips):
        if vc_spec.duration_sec is not None:
            durations[i] = vc_spec.duration_sec
    return durations


def _visual_clips(
    scene_spec,
    base: Path,
    asset_root: Path,
    scene_duration: float,
    voiceover_path: Path | None = None,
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
        if status_cb:
            status_cb(f"transcribing {scene_spec.id}")
        transcription = transcribe(
            voiceover_path,
            cache_dir=getattr(settings, "whisper_cache_dir", None),
        )
        if status_cb:
            status_cb(f"inferring visual timing for {scene_spec.id}")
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
                description=getattr(vc, "description", None),
            )
            for vc, d in zip(raw_clips, durations)
        ]

    try:
        durations = _distribute_durations(raw_clips, scene_duration)
    except ValueError as exc:
        raise ValueError(
            f"Scene '{scene_spec.id}': {exc}"
        ) from exc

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
) -> AudioSettings:
    music: list[MusicSettings] = []
    for ms in spec.music:
        path = _resolve_asset(ms.path, base=base, asset_root=asset_root)
        duration_sec = ms.duration_sec
        start_sec = ms.start_sec
        if ms.align == "end":
            duration_sec = duration_sec if duration_sec is not None else probe_duration_sec(path)
            end_at = max(0.0, total_duration_sec - ms.end_offset_sec)
            start_sec = max(0.0, end_at - duration_sec)
            duration_sec = max(0.0, end_at - start_sec)
        music.append(MusicSettings(
            path=path,
            volume_db=ms.volume_db,
            fade_in_sec=ms.fade_in_sec,
            fade_out_sec=ms.fade_out_sec,
            align=ms.align,
            extend_to=ms.extend_to,
            loop=ms.loop,
            loop_count=ms.loop_count,
            start_sec=start_sec,
            end_offset_sec=ms.end_offset_sec,
            duration_sec=duration_sec,
        ))
    cleanup = VoiceoverCleanupSettings(
        enabled=spec.voiceover_cleanup.enabled,
        highpass_hz=spec.voiceover_cleanup.highpass_hz,
        noise_floor_db=spec.voiceover_cleanup.noise_floor_db,
    )
    return AudioSettings(
        music=music,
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
        agent_cache_dir=cache_root / "agent",
    )
    output = _output_settings(manifest.output)

    scenes: list[Scene] = []
    cursor = 0.0
    if manifest.intro:
        cursor += manifest.intro.duration_sec

    for scene_spec in manifest.scenes:
        vo_path = _resolve_asset(scene_spec.voiceover, base=base, asset_root=asset_root)
        duration = probe_duration_sec(vo_path)
        clips = _visual_clips(
            scene_spec,
            base=base,
            asset_root=asset_root,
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
        ),
        intro=intro,
        outro=outro,
    )
