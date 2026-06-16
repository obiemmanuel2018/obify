from __future__ import annotations

from pathlib import Path

from obify.core.operations import write_operation_event
from obify.core.run_context import new_run_id, utc_now_iso
from obify.generation.cache import write_generation_summary
from obify.generation.cost import estimate_job_cost, estimate_plan_cost
from obify.generation.errors import GenerationCostError
from obify.generation.adaptation import template_adaptation_metadata
from obify.generation.jobs import (
    GenerationJobResult,
    GenerationPipelineResult,
    GenerationStageResult,
)
from obify.generation.models import JobStatus
from obify.generation.music import build_music
from obify.generation.motion import build_motion
from obify.generation.planner import plan_generation
from obify.generation.providers import ProviderRegistry
from obify.generation.providers.base import ProgressCallback
from obify.generation.runner import RetryPolicy
from obify.generation.sfx import build_sound_effects
from obify.generation.stills import build_stills
from obify.generation.video import build_video
from obify.generation.voiceover import build_voiceovers


def generate_all_assets(
    video_dir: Path,
    *,
    force: bool = False,
    dry_run: bool = False,
    providers: ProviderRegistry | None = None,
    provider_override: str | None = None,
    max_cost_usd: float | None = None,
    retry_policy: RetryPolicy | None = None,
    run_id: str | None = None,
    progress_callback: ProgressCallback | None = None,
    scene_ids: set[str] | None = None,
) -> GenerationPipelineResult:
    stages: list[GenerationStageResult] = []
    run_id = run_id or new_run_id("generation")
    if max_cost_usd is not None:
        estimate = estimate_plan_cost(
            plan_generation(video_dir, include_existing=not force, scene_ids=scene_ids)
        )
        if estimate.total_usd > max_cost_usd:
            raise GenerationCostError(
                f"estimated generation cost ${estimate.total_usd:.2f} exceeds "
                f"limit ${max_cost_usd:.2f}"
            )

    voiceovers = build_voiceovers(
        video_dir,
        force=force,
        dry_run=dry_run,
        providers=providers,
        provider_override=provider_override,
        retry_policy=retry_policy,
        run_id=run_id,
        progress_callback=progress_callback,
        scene_ids=scene_ids,
    )
    stages.append(GenerationStageResult(name="voiceover", run=voiceovers.run))
    if voiceovers.run.failed:
        return _finish(video_dir, GenerationPipelineResult(stages=stages), dry_run=dry_run, run_id=run_id, scene_ids=scene_ids)

    stills = build_stills(
        video_dir,
        force=force,
        dry_run=dry_run,
        providers=providers,
        provider_override=provider_override,
        retry_policy=retry_policy,
        run_id=run_id,
        progress_callback=progress_callback,
        scene_ids=scene_ids,
    )
    stages.append(GenerationStageResult(name="stills", run=stills.run))
    if stills.run.failed:
        return _finish(video_dir, GenerationPipelineResult(stages=stages), dry_run=dry_run, run_id=run_id, scene_ids=scene_ids)

    music = build_music(
        video_dir,
        force=force,
        dry_run=dry_run,
        providers=providers,
        provider_override=provider_override,
        retry_policy=retry_policy,
        run_id=run_id,
        progress_callback=progress_callback,
        scene_ids=scene_ids,
    )
    stages.append(GenerationStageResult(name="music", run=music.run))
    if music.run.failed:
        return _finish(video_dir, GenerationPipelineResult(stages=stages), dry_run=dry_run, run_id=run_id, scene_ids=scene_ids)

    sound_effects = build_sound_effects(
        video_dir,
        force=force,
        dry_run=dry_run,
        providers=providers,
        provider_override=provider_override,
        retry_policy=retry_policy,
        run_id=run_id,
        progress_callback=progress_callback,
        scene_ids=scene_ids,
    )
    stages.append(GenerationStageResult(name="sfx", run=sound_effects.run))
    if sound_effects.run.failed:
        return _finish(video_dir, GenerationPipelineResult(stages=stages), dry_run=dry_run, run_id=run_id, scene_ids=scene_ids)

    motion = build_motion(
        video_dir,
        force=force,
        dry_run=dry_run,
        providers=providers,
        provider_override=provider_override,
        retry_policy=retry_policy,
        run_id=run_id,
        progress_callback=progress_callback,
        scene_ids=scene_ids,
    )
    stages.append(GenerationStageResult(name="motion", run=motion.run))
    if motion.run.failed:
        return _finish(video_dir, GenerationPipelineResult(stages=stages), dry_run=dry_run, run_id=run_id, scene_ids=scene_ids)

    video = build_video(
        video_dir,
        force=force,
        dry_run=dry_run,
        providers=providers,
        provider_override=provider_override,
        retry_policy=retry_policy,
        run_id=run_id,
        progress_callback=progress_callback,
        scene_ids=scene_ids,
    )
    stages.append(GenerationStageResult(name="video", run=video.run))

    return _finish(video_dir, GenerationPipelineResult(stages=stages), dry_run=dry_run, run_id=run_id, scene_ids=scene_ids)


def _finish(
    video_dir: Path,
    result: GenerationPipelineResult,
    *,
    dry_run: bool,
    run_id: str,
    scene_ids: set[str] | None = None,
) -> GenerationPipelineResult:
    if not dry_run:
        scope_id = _scene_scope_id(scene_ids)
        write_generation_summary(
            video_dir,
            _summary_payload(result, run_id=run_id),
            scope_id=scope_id,
        )
        write_operation_event(
            video_dir,
            event="generation.completed",
            run_id=run_id,
            status="ok" if result.ok else "failed",
            details={
                "total_jobs": len(result.results),
                "failed_jobs": len(result.failed),
                "scope_id": scope_id,
            },
        )
    return result


def _scene_scope_id(scene_ids: set[str] | None) -> str | None:
    if not scene_ids:
        return None
    return "-".join(sorted(scene_ids))


def _summary_payload(result: GenerationPipelineResult, *, run_id: str) -> dict:
    counts = {status.value: 0 for status in JobStatus}
    jobs: list[dict] = []
    cost_total_usd = 0.0
    for stage in result.stages:
        for item in stage.run.results:
            counts[item.status.value] += 1
            job_cost = _job_cost_payload(item)
            cost_total_usd += job_cost["estimated_total_usd"]
            jobs.append(_job_summary_payload(item, stage_name=stage.name, cost=job_cost))
    return {
        "version": 2,
        "run_id": run_id,
        "generated_at": utc_now_iso(),
        "ok": result.ok,
        "total_jobs": len(result.results),
        "counts": counts,
        "estimated_total_usd": round(cost_total_usd, 6),
        "jobs": jobs,
        "outputs": jobs,
    }


def _job_summary_payload(
    item: GenerationJobResult,
    *,
    stage_name: str,
    cost: dict,
) -> dict:
    job = item.job
    payload = {
        "stage": stage_name,
        "asset_type": job.asset_type.value,
        "scene_id": job.scene_id,
        "status": item.status.value,
        "provider": job.provider,
        "model": job.model,
        "preset": job.preset,
        "source_path": str(job.source_path) if job.source_path else None,
        "output_path": str(job.output_path),
        "input_hash": item.input_hash,
        "attempts": item.attempts,
        "provider_job_id": item.provider_job_id,
        "error": item.error,
        "params": dict(sorted(job.params.items())),
        "timing_source": _job_timing_source(job),
        "cost": cost,
    }
    character_lock = _job_character_lock(job)
    if character_lock is not None:
        payload["character_lock"] = character_lock
    adaptation = template_adaptation_metadata(job) or job.params.get("template_adaptation")
    if adaptation:
        payload["template_adaptation"] = adaptation
    return payload


def _job_character_lock(job) -> dict | None:
    characters = job.params.get("characters") or []
    if not characters:
        return None
    references = job.params.get("character_reference_images") or []
    return {
        "characters": list(characters),
        "lock_strength": job.params.get("character_lock_strength"),
        "reference_image_count": len(references),
        "approved": bool(job.params.get("character_references_approved")),
    }


def _job_cost_payload(item: GenerationJobResult) -> dict:
    if item.status != JobStatus.SUCCEEDED:
        return {
            "estimated_total_usd": 0.0,
            "unit_cost_usd": 0.0,
            "unit_label": "job",
            "quantity": 0.0,
            "estimated": False,
            "timing_source": _job_timing_source(item.job),
        }
    line = estimate_job_cost(item.job)
    quantity = line.quantity if line.quantity is not None else line.count
    return {
        "estimated_total_usd": round(line.total_usd, 6),
        "unit_cost_usd": line.unit_cost_usd,
        "unit_label": line.unit_label,
        "quantity": quantity,
        "estimated": True,
        "timing_source": line.timing_source,
    }


def _job_timing_source(job) -> str | None:
    value = job.params.get("timing_source")
    return str(value) if value is not None else None
