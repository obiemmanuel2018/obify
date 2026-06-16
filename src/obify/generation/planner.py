from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from obify.core.manifest import (
    GeneratedMotionVisualClipSpec,
    GeneratedVideoVisualClipSpec,
    GeneratedStillSpec,
    GeneratedStillVisualClipSpec,
    GeneratedVoiceoverSpec,
    GenerationSpec,
    AmbienceSpec,
    ManifestModel,
    MusicSpec,
    SoundEffectSpec,
    load_manifest,
)
from obify.core.characters import character_lock_context, load_character_registry
from obify.generation.adaptation import template_adaptation_metadata
from obify.generation.models import AssetType, GenerationJob, GenerationPlan, JobStatus
from obify.generation.motion_intent import depthflow_motion_intent
from obify.generation.timing import load_voiceover_timing_cache
from obify.generation.voiceover_tts_validation import validate_voiceover_tts_text

TIMING_SOURCE_HINT = "hint"
TIMING_SOURCE_MEASURED_VOICEOVER = "measured_voiceover"
VOICEOVER_CONTEXT_MAX_CHARS = 800


def plan_generation(
    video_dir: Path,
    *,
    include_existing: bool = True,
    voiceover_durations: dict[str, float] | None = None,
    include_timing_hints: bool = False,
    scene_ids: set[str] | None = None,
) -> GenerationPlan:
    manifest = load_manifest(video_dir / "manifest.yaml")
    character_registry = load_character_registry(video_dir)
    voiceover_durations = voiceover_durations or load_voiceover_timing_cache(video_dir)
    voiceover_context = _voiceover_continuity_context(manifest)
    jobs: list[GenerationJob] = []
    reusable_audio: dict[tuple[Any, ...], GenerationJob] = {}
    for scene in manifest.scenes:
        if scene.still is not None:
            jobs.append(
                _still_job(
                    video_dir,
                    manifest,
                    scene.id,
                    scene.still,
                    include_existing,
                    character_ids=tuple(scene.characters) + tuple(scene.still.characters),
                    character_registry=character_registry,
                )
            )

        if isinstance(scene.voiceover, GeneratedVoiceoverSpec):
            jobs.append(
                _voiceover_job(
                    video_dir,
                    manifest,
                    scene.id,
                    scene.voiceover,
                    include_existing,
                    continuity_context=voiceover_context.get(scene.id, {}),
                )
            )

        for visual_index, visual in enumerate(scene.visuals, start=1):
            if isinstance(visual, GeneratedStillVisualClipSpec):
                jobs.append(
                    _still_job(
                        video_dir,
                        manifest,
                        scene.id,
                        GeneratedStillSpec(
                            type="generated",
                            output=visual.output,
                            characters=visual.characters,
                            generation=visual.generation,
                        ),
                        include_existing,
                        character_ids=tuple(scene.characters) + tuple(visual.characters),
                        character_registry=character_registry,
                    )
                )
                depthflow_job = _depthflow_motion_job_from_still(
                    video_dir,
                    manifest,
                    scene.id,
                    visual,
                    include_existing,
                    clip_id=visual.id or f"{scene.id}_clip_{visual_index:02d}",
                    voiceover_durations=voiceover_durations,
                    include_timing_hints=include_timing_hints,
                )
                if depthflow_job is not None:
                    jobs.append(depthflow_job)
            if isinstance(visual, GeneratedMotionVisualClipSpec):
                source_still_job = _motion_source_still_job(
                    video_dir,
                    manifest,
                    scene.id,
                    visual,
                    include_existing,
                    character_ids=tuple(scene.characters) + tuple(visual.characters),
                    character_registry=character_registry,
                )
                if source_still_job is not None:
                    jobs.append(source_still_job)
                jobs.append(
                    _motion_job(
                        video_dir,
                        manifest,
                        scene.id,
                        visual,
                        include_existing,
                        clip_id=visual.id or f"{scene.id}_clip_{visual_index:02d}",
                        voiceover_durations=voiceover_durations,
                        include_timing_hints=include_timing_hints,
                    )
                )
            if isinstance(visual, GeneratedVideoVisualClipSpec):
                source_still_job = _video_source_still_job(
                    video_dir,
                    manifest,
                    scene.id,
                    visual,
                    include_existing,
                    character_ids=tuple(scene.characters) + tuple(visual.characters),
                    character_registry=character_registry,
                )
                if source_still_job is not None:
                    jobs.append(source_still_job)
                jobs.append(
                    _video_job(
                        video_dir,
                        manifest,
                        scene.id,
                        visual,
                        include_existing,
                        clip_id=visual.id or f"{scene.id}_clip_{visual_index:02d}",
                        voiceover_durations=voiceover_durations,
                        include_timing_hints=include_timing_hints,
                    )
                )

    for index, music in enumerate(manifest.audio.music):
        if _is_generated_music(music):
            job = _music_job(
                video_dir,
                manifest,
                index,
                music,
                include_existing,
                voiceover_durations=voiceover_durations,
            )
            reusable = _audio_reuse_job(job, reusable_audio)
            if reusable is not None:
                jobs.append(reusable)
    for index, effect in enumerate(manifest.audio.sound_effects):
        if _is_generated_sfx(effect):
            job = _sfx_job(
                video_dir,
                manifest,
                index,
                effect,
                include_existing,
            )
            reusable = _audio_reuse_job(job, reusable_audio)
            if reusable is not None:
                jobs.append(reusable)
    for index, bed in enumerate(manifest.audio.ambience):
        if _is_generated_ambience(bed):
            job = _ambience_job(
                video_dir,
                manifest,
                index,
                bed,
                include_existing,
            )
            reusable = _audio_reuse_job(job, reusable_audio)
            if reusable is not None:
                jobs.append(reusable)

    if scene_ids is not None:
        jobs = [
            job
            for job in jobs
            if _job_applies_to_scenes(job, scene_ids, manifest)
        ]
    return GenerationPlan(video_dir=video_dir, jobs=jobs)


def _job_applies_to_scenes(
    job: GenerationJob,
    selected: set[str],
    manifest: ManifestModel,
) -> bool:
    if job.scene_id in selected:
        return True
    scene_ids = [scene.id for scene in manifest.scenes]
    start_scene_id = job.params.get("start_scene_id")
    end_scene_id = job.params.get("end_scene_id") or start_scene_id
    if isinstance(start_scene_id, str) and isinstance(end_scene_id, str):
        try:
            start = scene_ids.index(start_scene_id)
            end = scene_ids.index(end_scene_id)
        except ValueError:
            return False
        return bool(set(scene_ids[start : end + 1]) & selected)
    clip_scene_ids = _visual_clip_scene_ids(manifest)
    start_clip_id = job.params.get("start_clip_id")
    end_clip_id = job.params.get("end_clip_id") or start_clip_id
    if isinstance(start_clip_id, str) and isinstance(end_clip_id, str):
        start_scene = clip_scene_ids.get(start_clip_id)
        end_scene = clip_scene_ids.get(end_clip_id)
        if start_scene is None or end_scene is None:
            return False
        try:
            start = scene_ids.index(start_scene)
            end = scene_ids.index(end_scene)
        except ValueError:
            return False
        return bool(set(scene_ids[start : end + 1]) & selected)
    if job.asset_type in {AssetType.MUSIC, AssetType.SFX}:
        return True
    return False


def _visual_clip_scene_ids(manifest: ManifestModel) -> dict[str, str]:
    return {
        visual.id or f"{scene.id}_clip_{index:02d}": scene.id
        for scene in manifest.scenes
        for index, visual in enumerate(scene.visuals, start=1)
    }


def _still_job(
    video_dir: Path,
    manifest: ManifestModel,
    scene_id: str,
    spec: GeneratedStillSpec,
    include_existing: bool,
    *,
    character_ids: tuple[str, ...] = (),
    character_registry=None,
) -> GenerationJob:
    defaults = manifest.generation.defaults.stills
    output = _resolve(video_dir, spec.output)
    lock = character_lock_context(
        video_dir,
        character_ids,
        registry=character_registry,
    )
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
        params={
            **_params(spec.generation, defaults),
            **lock.to_params(),
            **_template_params(video_dir, scene_id),
        },
    )


def _voiceover_job(
    video_dir: Path,
    manifest: ManifestModel,
    scene_id: str,
    spec: GeneratedVoiceoverSpec,
    include_existing: bool,
    *,
    continuity_context: dict[str, str] | None = None,
) -> GenerationJob:
    defaults = manifest.generation.defaults.voiceover
    output = _resolve(video_dir, spec.output)
    provider = spec.generation.provider or defaults.provider
    model = spec.generation.model or defaults.model
    params = _params(spec.generation, defaults)
    params.update(continuity_context or {})
    prompt = spec.generation.text or ""
    prompt_mode = "clean_text"
    if spec.generation.tts_text:
        validation = validate_voiceover_tts_text(
            voiceover=spec.generation.text,
            tts_text=spec.generation.tts_text,
        )
        if validation.ok:
            prompt = spec.generation.tts_text
            prompt_mode = "tts_text"
        else:
            params["voiceover_tts_rejected"] = validation.reason or "invalid voiceover_tts"
    if spec.generation.text:
        params["voiceover_text"] = spec.generation.text
    if spec.generation.tts_text:
        params["voiceover_tts"] = spec.generation.tts_text
    params["voiceover_prompt_mode"] = prompt_mode
    return GenerationJob(
        scene_id=scene_id,
        asset_type=AssetType.VOICEOVER,
        output_path=output,
        provider=provider,
        model=model,
        preset=spec.generation.preset or defaults.preset,
        prompt=prompt,
        status=_status(output, include_existing),
        reason=_reason(output, include_existing),
        params=params,
    )


def _motion_job(
    video_dir: Path,
    manifest: ManifestModel,
    scene_id: str,
    spec: GeneratedMotionVisualClipSpec,
    include_existing: bool,
    *,
    clip_id: str,
    voiceover_durations: dict[str, float],
    include_timing_hints: bool,
) -> GenerationJob:
    defaults = manifest.generation.defaults.motion
    output = _resolve(video_dir, spec.output)
    provider = spec.generation.provider or defaults.provider
    preset = spec.generation.preset or defaults.preset
    params = _params(spec.generation, defaults)
    duration_sec = voiceover_durations.get(scene_id)
    if duration_sec is not None:
        params["duration_sec"] = duration_sec
        params["timing_source"] = TIMING_SOURCE_MEASURED_VOICEOVER
    elif params.get("duration_sec") is not None:
        params.pop("duration_sec", None)
        if include_timing_hints:
            params["timing_source"] = TIMING_SOURCE_HINT
    params["clip_id"] = clip_id
    params.update(_template_params(video_dir, scene_id))
    params["motion_intent"] = depthflow_motion_intent(
        camera=spec.camera,
        preset=preset,
    ).to_params()
    return GenerationJob(
        scene_id=scene_id,
        asset_type=AssetType.MOTION,
        output_path=output,
        provider=provider,
        model=spec.generation.model or defaults.model,
        preset=preset,
        source_path=_resolve(video_dir, spec.source),
        prompt=spec.generation.prompt,
        status=_status(output, include_existing),
        reason=_reason(output, include_existing),
        params=params,
    )


def _video_job(
    video_dir: Path,
    manifest: ManifestModel,
    scene_id: str,
    spec: GeneratedVideoVisualClipSpec,
    include_existing: bool,
    *,
    clip_id: str,
    voiceover_durations: dict[str, float],
    include_timing_hints: bool,
) -> GenerationJob:
    defaults = manifest.generation.defaults.video
    motion_defaults = manifest.generation.defaults.motion
    output = _resolve(video_dir, spec.output)
    provider = spec.generation.provider or defaults.provider
    model = (
        spec.generation.model
        or (motion_defaults.model if spec.source else None)
        or defaults.model
    )
    params = _params(spec.generation, defaults)
    duration_sec = voiceover_durations.get(scene_id)
    if duration_sec is not None:
        params["duration_sec"] = duration_sec
        params["timing_source"] = TIMING_SOURCE_MEASURED_VOICEOVER
    elif params.get("duration_sec") is not None:
        params.pop("duration_sec", None)
        if include_timing_hints:
            params["timing_source"] = TIMING_SOURCE_HINT
    params["clip_id"] = clip_id
    params.update(_template_params(video_dir, scene_id))
    params["generation_mode"] = "image_to_video" if spec.source else "text_to_video"
    return GenerationJob(
        scene_id=scene_id,
        asset_type=AssetType.VIDEO,
        output_path=output,
        provider=provider,
        model=model,
        preset=spec.generation.preset or defaults.preset,
        source_path=_resolve(video_dir, spec.source) if spec.source else None,
        prompt=spec.generation.prompt,
        status=_status(output, include_existing),
        reason=_reason(output, include_existing),
        params=params,
    )


def _depthflow_motion_job_from_still(
    video_dir: Path,
    manifest: ManifestModel,
    scene_id: str,
    spec: GeneratedStillVisualClipSpec,
    include_existing: bool,
    *,
    clip_id: str,
    voiceover_durations: dict[str, float],
    include_timing_hints: bool,
) -> GenerationJob | None:
    defaults = manifest.generation.defaults.motion
    if defaults.provider not in {"depthflow", "fal"}:
        return None
    if not _still_has_depthflow_motion(spec):
        return None

    output = _resolve(video_dir, _depthflow_motion_output(clip_id))
    params = _params(GenerationSpec(), defaults)
    duration_sec = voiceover_durations.get(scene_id)
    if duration_sec is not None:
        params["duration_sec"] = duration_sec
        params["timing_source"] = TIMING_SOURCE_MEASURED_VOICEOVER
    elif params.get("duration_sec") is not None:
        params.pop("duration_sec", None)
        if include_timing_hints:
            params["timing_source"] = TIMING_SOURCE_HINT
    params["clip_id"] = clip_id
    params.update(_template_params(video_dir, scene_id))
    params["source_visual_type"] = "generated_still"
    params["motion_intent"] = depthflow_motion_intent(
        camera=spec.camera,
        preset=spec.ken_burns or defaults.preset,
    ).to_params()

    return GenerationJob(
        scene_id=scene_id,
        asset_type=AssetType.MOTION,
        output_path=output,
        provider=defaults.provider,
        model=defaults.model,
        preset=spec.ken_burns or defaults.preset,
        source_path=_resolve(video_dir, spec.output),
        prompt=spec.generation.prompt,
        status=_status(output, include_existing),
        reason=_reason(output, include_existing),
        params=params,
    )


def _still_has_depthflow_motion(spec: GeneratedStillVisualClipSpec) -> bool:
    if spec.camera is not None:
        return True
    return spec.ken_burns is not None and spec.ken_burns != "hold"


def _depthflow_motion_output(clip_id: str) -> str:
    return f"assets/motion/{clip_id}.mp4"


def _motion_source_still_job(
    video_dir: Path,
    manifest: ManifestModel,
    scene_id: str,
    spec: GeneratedMotionVisualClipSpec,
    include_existing: bool,
    *,
    character_ids: tuple[str, ...] = (),
    character_registry=None,
) -> GenerationJob | None:
    generation = spec.source_generation
    if generation is None:
        return None
    return _still_job(
        video_dir,
        manifest,
        scene_id,
        GeneratedStillSpec(
            type="generated",
            output=spec.source,
            characters=spec.characters,
            generation=generation,
        ),
        include_existing,
        character_ids=character_ids,
        character_registry=character_registry,
    )


def _video_source_still_job(
    video_dir: Path,
    manifest: ManifestModel,
    scene_id: str,
    spec: GeneratedVideoVisualClipSpec,
    include_existing: bool,
    *,
    character_ids: tuple[str, ...] = (),
    character_registry=None,
) -> GenerationJob | None:
    if not spec.source or spec.source_generation is None:
        return None
    return _still_job(
        video_dir,
        manifest,
        scene_id,
        GeneratedStillSpec(
            type="generated",
            output=spec.source,
            characters=spec.characters,
            generation=spec.source_generation,
        ),
        include_existing,
        character_ids=character_ids,
        character_registry=character_registry,
    )


def _music_job(
    video_dir: Path,
    manifest: ManifestModel,
    index: int,
    spec: MusicSpec,
    include_existing: bool,
    *,
    voiceover_durations: dict[str, float],
) -> GenerationJob:
    defaults = manifest.generation.defaults.music
    output = _resolve(video_dir, spec.path)
    generation = spec.generation
    duration_sec, timing_source = _music_duration(
        spec,
        generation,
        defaults,
        manifest=manifest,
        voiceover_durations=voiceover_durations,
    )
    start_sec, _ = _music_range_timing(spec, manifest, voiceover_durations)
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
                    "mix": spec.mix.model_dump(mode="json"),
                    "loop": True if spec.start_scene_id and spec.role == "bed" else spec.loop,
                    "start_sec": start_sec if start_sec is not None else spec.start_sec,
                    "duration_sec": duration_sec,
                    "timing_source": timing_source,
                    "start_scene_id": spec.start_scene_id,
                    "end_scene_id": spec.end_scene_id or spec.start_scene_id,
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
    output = _resolve(video_dir, spec.path)
    generation = spec.generation
    defaults = manifest.generation.defaults.sfx
    provider = generation.provider or defaults.provider
    params = _params(generation, defaults)
    params.pop("duration_sec", None)
    start_clip_id = spec.start_clip_id or _first_visual_clip_id(manifest)
    end_clip_id = spec.end_clip_id or start_clip_id
    return GenerationJob(
        scene_id=f"sfx-{index + 1:02d}",
        asset_type=AssetType.SFX,
        output_path=output,
        provider=provider,
        model=generation.model or defaults.model,
        preset=generation.preset or defaults.preset,
        prompt=generation.prompt or generation.text,
        status=_status(output, include_existing),
        reason=_reason(output, include_existing),
        params={
            **params,
            **{
                key: value
                for key, value in {
                    "mix": spec.mix.model_dump(mode="json"),
                    "loop": spec.loop,
                    "start_sec": spec.start_sec,
                    "prompt_influence": spec.prompt_influence,
                    "start_clip_id": start_clip_id,
                    "end_clip_id": end_clip_id,
                }.items()
                if value is not None
            },
        },
    )


def _ambience_job(
    video_dir: Path,
    manifest: ManifestModel,
    index: int,
    spec: AmbienceSpec,
    include_existing: bool,
) -> GenerationJob:
    output = _resolve(video_dir, spec.path)
    generation = spec.generation
    defaults = manifest.generation.defaults.sfx
    provider = generation.provider or defaults.provider
    params = _params(generation, defaults)
    params.pop("duration_sec", None)
    return GenerationJob(
        scene_id=f"ambience-{index + 1:02d}",
        asset_type=AssetType.SFX,
        output_path=output,
        provider=provider,
        model=generation.model or defaults.model,
        preset=generation.preset or defaults.preset,
        prompt=generation.prompt or generation.text,
        status=_status(output, include_existing),
        reason=_reason(output, include_existing),
        params={
            **params,
            **{
                key: value
                for key, value in {
                    "mix": spec.mix.model_dump(mode="json"),
                    "loop": spec.loop,
                    "start_sec": spec.start_sec,
                    "audio_layer": "ambience",
                    "start_scene_id": spec.start_scene_id,
                    "end_scene_id": spec.end_scene_id or spec.start_scene_id,
                    "starts_before_scene_sec": spec.starts_before_scene_sec,
                    "ends_after_scene_sec": spec.ends_after_scene_sec,
                }.items()
                if value is not None
            },
        },
    )


def _first_visual_clip_id(manifest: ManifestModel) -> str | None:
    for scene in manifest.scenes:
        if not scene.visuals:
            continue
        first = scene.visuals[0]
        return first.id or f"{scene.id}_clip_01"
    return None


def _resolve(video_dir: Path, raw: str) -> Path:
    return (video_dir / raw).resolve()


def _voiceover_continuity_context(manifest: ManifestModel) -> dict[str, dict[str, str]]:
    generated = [
        (scene.id, _voiceover_context_text(scene.voiceover))
        for scene in manifest.scenes
        if isinstance(scene.voiceover, GeneratedVoiceoverSpec)
    ]
    context: dict[str, dict[str, str]] = {}
    for index, (scene_id, text) in enumerate(generated):
        if not text:
            continue
        values: dict[str, str] = {}
        if index > 0:
            previous = _text_tail(generated[index - 1][1], VOICEOVER_CONTEXT_MAX_CHARS)
            if previous:
                values["previous_text"] = previous
        if index + 1 < len(generated):
            next_text = _text_head(generated[index + 1][1], VOICEOVER_CONTEXT_MAX_CHARS)
            if next_text:
                values["next_text"] = next_text
        if values:
            context[scene_id] = values
    return context


def _voiceover_context_text(spec) -> str:
    if not isinstance(spec, GeneratedVoiceoverSpec):
        return ""
    return _compact_context_text(spec.generation.text or "")


def _text_head(text: str, max_chars: int) -> str:
    text = _compact_context_text(text)
    if len(text) <= max_chars:
        return text
    boundary = text.rfind(" ", 0, max_chars + 1)
    if boundary < max_chars // 2:
        boundary = max_chars
    return text[:boundary].rstrip(" ,.;:")


def _text_tail(text: str, max_chars: int) -> str:
    text = _compact_context_text(text)
    if len(text) <= max_chars:
        return text
    start = len(text) - max_chars
    boundary = text.find(" ", start)
    if boundary < 0 or boundary > start + (max_chars // 2):
        boundary = start
    return text[boundary:].lstrip(" ,.;:")


def _compact_context_text(text: str) -> str:
    return " ".join(text.strip().split())


def _audio_reuse_job(
    job: GenerationJob,
    reusable_audio: dict[tuple[Any, ...], GenerationJob],
) -> GenerationJob | None:
    signature = _audio_reuse_signature(job)
    if signature is None:
        return job
    canonical = reusable_audio.get(signature)
    if canonical is None:
        reusable_audio[signature] = job
        return job
    if canonical.output_path.resolve() == job.output_path.resolve():
        return None
    params = {
        **job.params,
        "reuse_from_output_path": str(canonical.output_path),
        "reuse_from_scene_id": canonical.scene_id,
    }
    return replace(
        job,
        status=JobStatus.CACHED,
        reason=f"reuses generated audio from {canonical.scene_id}",
        params=params,
    )


def _audio_reuse_signature(job: GenerationJob) -> tuple[Any, ...] | None:
    if job.asset_type not in {AssetType.MUSIC, AssetType.SFX}:
        return None
    prompt = _normalized_text(job.prompt)
    if not prompt:
        return None
    return (
        job.asset_type.value,
        _normalized_text(job.provider),
        _normalized_text(job.model),
        _normalized_text(job.preset),
        prompt,
        _duration_key(job.params.get("duration_sec")),
        _normalized_text(job.params.get("negative_prompt")),
        job.params.get("seed"),
        _duration_key(job.params.get("prompt_influence")),
    )


def _status(path: Path, include_existing: bool) -> JobStatus:
    if include_existing and path.exists():
        return JobStatus.SKIPPED
    return JobStatus.PENDING


def _reason(path: Path, include_existing: bool) -> str:
    if include_existing and path.exists():
        return "output already exists"
    return "output missing"


def _normalized_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = " ".join(value.strip().lower().split())
    return normalized or None


def _duration_key(value: Any) -> float | None:
    try:
        return round(float(value), 3)
    except (TypeError, ValueError):
        return None


def _params(generation: GenerationSpec, defaults) -> dict[str, object]:
    values = {
        "duration_sec": generation.duration_sec or defaults.duration_sec,
        "resolution": generation.resolution or defaults.resolution,
        "size": generation.size or defaults.size,
        "voice": generation.voice or defaults.voice,
        "reference_model": generation.reference_model or defaults.reference_model,
        "negative_prompt": generation.negative_prompt,
        "seed": generation.seed,
    }
    return {key: value for key, value in values.items() if value is not None}


def _music_duration(
    spec: MusicSpec,
    generation: GenerationSpec,
    defaults,
    *,
    manifest: ManifestModel,
    voiceover_durations: dict[str, float],
) -> tuple[float | None, str | None]:
    _, range_duration = _music_range_timing(spec, manifest, voiceover_durations)
    if range_duration is not None:
        return range_duration, TIMING_SOURCE_MEASURED_VOICEOVER
    duration = generation.duration_sec or spec.duration_sec or defaults.duration_sec
    if duration is not None:
        return duration, TIMING_SOURCE_HINT
    return None, None


def _music_range_timing(
    spec: MusicSpec,
    manifest: ManifestModel,
    voiceover_durations: dict[str, float],
) -> tuple[float | None, float | None]:
    if not spec.start_scene_id or not voiceover_durations:
        return None, None
    end_scene_id = spec.end_scene_id or spec.start_scene_id
    scene_ids = [scene.id for scene in manifest.scenes]
    try:
        start_index = scene_ids.index(spec.start_scene_id)
        end_index = scene_ids.index(end_scene_id)
    except ValueError:
        return None, None
    if end_index < start_index:
        return None, None
    needed = scene_ids[: end_index + 1]
    if any(scene_id not in voiceover_durations for scene_id in needed):
        return None, None
    start_sec = round(sum(voiceover_durations[scene_id] for scene_id in scene_ids[:start_index]), 2)
    duration_sec = round(
        sum(voiceover_durations[scene_id] for scene_id in scene_ids[start_index : end_index + 1]),
        2,
    )
    return start_sec, duration_sec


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


def _is_generated_ambience(spec: AmbienceSpec) -> bool:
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
        )
    )


def _template_params(video_dir: Path, scene_id: str) -> dict[str, Any]:
    context = _scene_template_direction_context(video_dir, scene_id)
    if not context:
        return {}
    preview = GenerationJob(
        scene_id=scene_id,
        asset_type=AssetType.STILL,
        output_path=Path(),
        params={"template_direction": context},
    )
    metadata = template_adaptation_metadata(preview)
    return {
        key: value
        for key, value in {
            "template_direction": context,
            "template_adaptation": metadata,
        }.items()
        if value
    }


def _scene_template_direction_context(video_dir: Path, scene_id: str) -> dict[str, Any]:
    direction_dir = Path(video_dir) / "cache" / "ae" / "directing"
    template_brief = _load_direction_json(direction_dir / "template-brief.json")
    if template_brief is None:
        return {}
    scene_slot_plan = _find_by_scene_id(
        (_load_direction_json(direction_dir / "scene-slot-plan.json") or {}).get("scenes"),
        scene_id,
    )
    visual_style = _find_by_scene_id(
        (_load_direction_json(direction_dir / "visual-style-briefs.json") or {}).get("briefs"),
        scene_id,
    )
    typography = _find_by_scene_id(
        (_load_direction_json(direction_dir / "typography-plan.json") or {}).get("scenes"),
        scene_id,
    )
    motion = _find_by_scene_id(
        (_load_direction_json(direction_dir / "motion-plan.json") or {}).get("scenes"),
        scene_id,
    )
    return {
        key: value
        for key, value in {
            "template": template_brief.get("template"),
            "render_mode": template_brief.get("render_mode"),
            "scene_slot_plan": scene_slot_plan,
            "visual_style_brief": visual_style,
            "typography_plan": typography,
            "motion_plan": motion,
        }.items()
        if value
    }


def _load_direction_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _find_by_scene_id(value: Any, scene_id: str) -> dict[str, Any] | None:
    if not isinstance(value, list):
        return None
    for item in value:
        if isinstance(item, dict) and item.get("scene_id") == scene_id:
            return item
    return None
