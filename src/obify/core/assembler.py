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


def _visual_clips(scene_spec, base: Path, scene_duration: float) -> list[VisualClip]:
    """Convert a list of VisualClipSpec (already normalised by the manifest layer)
    into VisualClip domain objects, distributing duration across implicit clips.
    """
    raw_clips = scene_spec.visuals  # always a list after manifest normalisation

    # Tally explicit durations
    explicit_total = sum(
        vc.duration_sec for vc in raw_clips if vc.duration_sec is not None
    )

    if explicit_total > scene_duration + 1e-9:
        raise ValueError(
            f"Scene '{scene_spec.id}': sum of explicit visual durations "
            f"({explicit_total:.3f}s) exceeds scene duration ({scene_duration:.3f}s)."
        )

    implicit_count = sum(1 for vc in raw_clips if vc.duration_sec is None)
    remaining = scene_duration - explicit_total
    implicit_dur = remaining / implicit_count if implicit_count > 0 else 0.0

    result: list[VisualClip] = []
    for vc in raw_clips:
        v = _visual(vc, base=base)
        dur = vc.duration_sec if vc.duration_sec is not None else implicit_dur
        result.append(VisualClip(visual=v, duration_sec=dur))
    return result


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


def assemble(manifest_path: Path) -> SceneList:
    """Load + validate manifest, resolve assets, probe VO durations,
    return a renderer-agnostic SceneList."""
    manifest: ManifestModel = load_manifest(manifest_path)
    base = manifest_path.parent

    scenes: list[Scene] = []
    cursor = 0.0
    if manifest.intro:
        cursor += manifest.intro.duration_sec

    for scene_spec in manifest.scenes:
        vo_path = resolve_asset(scene_spec.voiceover, base=base)
        duration = probe_duration_sec(vo_path)
        clips = _visual_clips(scene_spec, base=base, scene_duration=duration)
        scenes.append(Scene(
            id=scene_spec.id,
            start_sec=cursor,
            duration_sec=duration,
            voiceover_path=vo_path,
            visuals=clips,
            transition_in=scene_spec.transition_in,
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
