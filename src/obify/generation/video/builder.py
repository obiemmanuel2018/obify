from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from obify.generation.models import AssetType, GenerationPlan, JobStatus
from obify.generation.motion.models import MotionBuildResult
from obify.generation.planner import plan_generation
from obify.generation.providers import ProviderRegistry
from obify.generation.providers.base import ProgressCallback
from obify.generation.qa import inspect_generated_output
from obify.generation.runner import RetryPolicy, run_generation_plan
from obify.generation.timing import load_voiceover_timing_cache, refresh_voiceover_timing_cache
from obify.generation.visual_timing import visual_clip_windows


def build_video(
    video_dir: Path,
    *,
    force: bool = False,
    dry_run: bool = False,
    providers: ProviderRegistry | None = None,
    provider_override: str | None = None,
    retry_policy: RetryPolicy | None = None,
    run_id: str | None = None,
    progress_callback: ProgressCallback | None = None,
    scene_ids: set[str] | None = None,
) -> MotionBuildResult:
    if not dry_run:
        voiceover_durations = refresh_voiceover_timing_cache(
            video_dir,
            require_complete=scene_ids is None,
        )
    else:
        voiceover_durations = load_voiceover_timing_cache(video_dir)
    full_plan = plan_generation(
        video_dir,
        include_existing=not force,
        voiceover_durations=voiceover_durations,
        include_timing_hints=scene_ids is not None,
        scene_ids=scene_ids,
    )
    video_jobs = full_plan.jobs_for(AssetType.VIDEO)
    source_still_jobs = _video_source_still_jobs(full_plan.jobs, video_jobs)
    if not dry_run:
        video_jobs = _resolve_video_timing(
            video_dir,
            video_jobs,
            voiceover_durations=voiceover_durations or {},
            scene_ids=scene_ids,
        )

    plan = GenerationPlan(video_dir=full_plan.video_dir, jobs=[*source_still_jobs, *video_jobs])
    run = run_generation_plan(
        plan,
        force=force,
        dry_run=dry_run,
        providers=providers,
        provider_override=provider_override,
        retry_policy=retry_policy,
        run_id=run_id,
        progress_callback=progress_callback,
    )

    if not dry_run:
        for result in run.results:
            if result.status in {JobStatus.SUCCEEDED, JobStatus.CACHED, JobStatus.SKIPPED}:
                inspect_generated_output(result.job)

    return MotionBuildResult(plan=plan, run=run)


def _video_source_still_jobs(jobs: list, video_jobs: list) -> list:
    source_paths = {
        job.source_path.resolve()
        for job in video_jobs
        if job.source_path is not None
    }
    if not source_paths:
        return []
    return [
        job
        for job in jobs
        if job.asset_type == AssetType.STILL and job.output_path.resolve() in source_paths
    ]


def _resolve_video_timing(
    video_dir: Path,
    jobs: list,
    *,
    voiceover_durations: dict[str, float],
    scene_ids: set[str] | None = None,
) -> list:
    if not jobs:
        return jobs
    windows = visual_clip_windows(
        video_dir,
        voiceover_durations,
        purpose="video",
        scene_ids=scene_ids,
    )
    return [_resolve_video_job_timing(job, windows) for job in jobs]


def _resolve_video_job_timing(job, windows: dict[str, tuple[float, float]]):
    clip_id = job.params.get("clip_id")
    if not clip_id:
        raise ValueError(f"video job {job.scene_id!r} requires clip_id for visual clip timing")
    window = windows.get(clip_id)
    if window is None:
        raise ValueError(f"video job {job.scene_id!r} references unknown clip_id {clip_id!r}")
    params = {
        **job.params,
        "start_sec": window[0],
        "duration_sec": float(window[1]),
        "timing_source": "measured_visual_clip",
    }
    return replace(job, params=params)
