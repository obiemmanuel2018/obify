from pathlib import Path

from obify.core.asset_resolver import resolve_asset
from obify.core.duration import probe_duration_sec
from obify.core.manifest import (
    ManifestModel,
    StillVisualSpec,
    MotionVisualSpec,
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
    if isinstance(spec, StillVisualSpec):
        return StillVisual(path=abs_path, ken_burns=spec.ken_burns)
    if isinstance(spec, MotionVisualSpec):
        return MotionVisual(path=abs_path, fit=spec.fit)
    raise TypeError(f"unknown visual spec: {spec!r}")


def _audio(spec, base: Path) -> AudioSettings:
    music = None
    if spec.music is not None:
        music = MusicSettings(
            path=resolve_asset(spec.music.path, base=base),
            volume_db=spec.music.volume_db,
            fade_in_sec=spec.music.fade_in_sec,
            fade_out_sec=spec.music.fade_out_sec,
        )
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
        visual = _visual(scene_spec.visual, base=base)
        scenes.append(Scene(
            id=scene_spec.id,
            start_sec=cursor,
            duration_sec=duration,
            voiceover_path=vo_path,
            visual=visual,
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
