from __future__ import annotations

from pathlib import Path

from obify.core.manifest import (
    GeneratedMotionVisualClipSpec,
    GeneratedStillSpec,
    GeneratedVoiceoverSpec,
    GenerationSpec,
    ManifestModel,
    MusicSpec,
    SoundEffectSpec,
    load_manifest,
)
from obify.generation.models import AssetType, GenerationJob, GenerationPlan, JobStatus
from obify.generation.timing import load_voiceover_timing_cache


def plan_generation(
    video_dir: Path,
    *,
    include_existing: bool = True,
    voiceover_durations: dict[str, float] | None = None,
) -> GenerationPlan:
    manifest = load_manifest(video_dir / "manifest.yaml")
    voiceover_durations = voiceover_durations or load_voiceover_timing_cache(video_dir)
    jobs: list[GenerationJob] = []
    for scene in manifest.scenes:
        if scene.still is not None:
            jobs.append(_still_job(video_dir, manifest, scene.id, scene.still, include_existing))

        if isinstance(scene.voiceover, GeneratedVoiceoverSpec):
            jobs.append(
                _voiceover_job(video_dir, manifest, scene.id, scene.voiceover, include_existing)
            )

        for visual in scene.visuals:
            if isinstance(visual, GeneratedMotionVisualClipSpec):
                jobs.append(
                    _motion_job(
                        video_dir,
                        manifest,
                        scene.id,
                        visual,
                        include_existing,
                        duration_sec=voiceover_durations.get(scene.id),
                    )
                )

    for index, music in enumerate(manifest.audio.music):
        if _is_generated_music(music):
            jobs.append(_music_job(video_dir, manifest, index, music, include_existing))
    for index, effect in enumerate(manifest.audio.sound_effects):
        if _is_generated_sfx(effect):
            jobs.append(_sfx_job(video_dir, manifest, index, effect, include_existing))

    return GenerationPlan(video_dir=video_dir, jobs=jobs)


def _still_job(
    video_dir: Path,
    manifest: ManifestModel,
    scene_id: str,
    spec: GeneratedStillSpec,
    include_existing: bool,
) -> GenerationJob:
    defaults = manifest.generation.defaults.stills
    output = _resolve(video_dir, spec.output)
    return GenerationJob(
        scene_id=scene_id,
        asset_type=AssetType.STILL,
        output_path=output,
        provider=spec.generation.provider or defaults.provider,
        model=spec.generation.model or defaults.model,
        preset=spec.generation.preset or defaults.preset,
        prompt=spec.generation.prompt,
        status=_status(output, include_existing),
        reason=_reason(output, include_existing),
        params=_params(spec.generation, defaults),
    )


def _voiceover_job(
    video_dir: Path,
    manifest: ManifestModel,
    scene_id: str,
    spec: GeneratedVoiceoverSpec,
    include_existing: bool,
) -> GenerationJob:
    defaults = manifest.generation.defaults.voiceover
    output = _resolve(video_dir, spec.output)
    return GenerationJob(
        scene_id=scene_id,
        asset_type=AssetType.VOICEOVER,
        output_path=output,
        provider=spec.generation.provider or defaults.provider,
        model=spec.generation.model or defaults.model,
        preset=spec.generation.preset or defaults.preset,
        prompt=spec.generation.text,
        status=_status(output, include_existing),
        reason=_reason(output, include_existing),
        params=_params(spec.generation, defaults),
    )


def _motion_job(
    video_dir: Path,
    manifest: ManifestModel,
    scene_id: str,
    spec: GeneratedMotionVisualClipSpec,
    include_existing: bool,
    *,
    duration_sec: float | None = None,
) -> GenerationJob:
    defaults = manifest.generation.defaults.motion
    output = _resolve(video_dir, spec.output)
    return GenerationJob(
        scene_id=scene_id,
        asset_type=AssetType.MOTION,
        output_path=output,
        provider=spec.generation.provider or defaults.provider,
        model=spec.generation.model or defaults.model,
        preset=spec.generation.preset or defaults.preset,
        source_path=_resolve(video_dir, spec.source),
        prompt=spec.generation.prompt,
        status=_status(output, include_existing),
        reason=_reason(output, include_existing),
        params={
            **_params(spec.generation, defaults),
            **({"duration_sec": duration_sec} if duration_sec is not None else {}),
        },
    )


def _music_job(
    video_dir: Path,
    manifest: ManifestModel,
    index: int,
    spec: MusicSpec,
    include_existing: bool,
) -> GenerationJob:
    defaults = manifest.generation.defaults.music
    output = _resolve(video_dir, spec.path)
    generation = spec.generation
    return GenerationJob(
        scene_id=f"music-{index + 1:02d}",
        asset_type=AssetType.MUSIC,
        output_path=output,
        provider=generation.provider or defaults.provider,
        model=generation.model or defaults.model,
        preset=generation.preset or defaults.preset,
        prompt=generation.prompt or generation.text,
        status=_status(output, include_existing),
        reason=_reason(output, include_existing),
        params={
            **_params(generation, defaults),
            **{
                key: value
                for key, value in {
                    "role": spec.role,
                    "volume_db": spec.volume_db,
                    "loop": spec.loop,
                    "start_sec": spec.start_sec,
                    "duration_sec": generation.duration_sec or spec.duration_sec or defaults.duration_sec,
                }.items()
                if value is not None
            },
        },
    )


def _sfx_job(
    video_dir: Path,
    manifest: ManifestModel,
    index: int,
    spec: SoundEffectSpec,
    include_existing: bool,
) -> GenerationJob:
    defaults = manifest.generation.defaults.sfx
    output = _resolve(video_dir, spec.path)
    generation = spec.generation
    return GenerationJob(
        scene_id=f"sfx-{index + 1:02d}",
        asset_type=AssetType.SFX,
        output_path=output,
        provider=generation.provider or defaults.provider,
        model=generation.model or defaults.model,
        preset=generation.preset or defaults.preset,
        prompt=generation.prompt or generation.text,
        status=_status(output, include_existing),
        reason=_reason(output, include_existing),
        params={
            **_params(generation, defaults),
            **{
                key: value
                for key, value in {
                    "volume_db": spec.volume_db,
                    "loop": spec.loop,
                    "start_sec": spec.start_sec,
                    "duration_sec": generation.duration_sec or spec.duration_sec or defaults.duration_sec,
                    "prompt_influence": spec.prompt_influence,
                }.items()
                if value is not None
            },
        },
    )


def _resolve(video_dir: Path, raw: str) -> Path:
    return (video_dir / raw).resolve()


def _status(path: Path, include_existing: bool) -> JobStatus:
    if include_existing and path.exists():
        return JobStatus.SKIPPED
    return JobStatus.PENDING


def _reason(path: Path, include_existing: bool) -> str:
    if include_existing and path.exists():
        return "output already exists"
    return "output missing"


def _params(generation: GenerationSpec, defaults) -> dict[str, object]:
    values = {
        "duration_sec": generation.duration_sec or defaults.duration_sec,
        "resolution": generation.resolution or defaults.resolution,
        "size": generation.size or defaults.size,
        "voice": generation.voice or defaults.voice,
        "negative_prompt": generation.negative_prompt,
        "seed": generation.seed,
    }
    return {key: value for key, value in values.items() if value is not None}


def _is_generated_music(spec: MusicSpec) -> bool:
    generation = spec.generation
    return any(
        value is not None
        for value in (
            generation.provider,
            generation.model,
            generation.preset,
            generation.prompt,
            generation.text,
            generation.negative_prompt,
            generation.duration_sec,
            generation.resolution,
            generation.size,
            generation.seed,
        )
    )


def _is_generated_sfx(spec: SoundEffectSpec) -> bool:
    generation = spec.generation
    return any(
        value is not None
        for value in (
            generation.provider,
            generation.model,
            generation.preset,
            generation.prompt,
            generation.text,
            generation.duration_sec,
            generation.seed,
            spec.prompt_influence,
        )
    )
