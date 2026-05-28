from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from obify.generation.models import AssetType, GenerationPlan, JobStatus
from obify.generation.planner import plan_generation
from obify.generation.providers import ProviderRegistry
from obify.generation.providers.base import ProgressCallback
from obify.generation.qa import inspect_generated_output
from obify.generation.runner import RetryPolicy, run_generation_plan
from obify.generation.sfx.models import SoundEffectsBuildResult
from obify.generation.sfx.validation import validate_sfx_job, validate_sfx_output
from obify.generation.timing import (
    refresh_voiceover_timing_cache,
)
from obify.generation.visual_timing import visual_clip_windows

ELEVENLABS_SFX_MIN_DURATION_SEC = 0.5
ELEVENLABS_SFX_MAX_DURATION_SEC = 30.0


def build_sound_effects(
    video_dir: Path,
    *,
    force: bool = False,
    dry_run: bool = False,
    providers: ProviderRegistry | None = None,
    provider_override: str | None = None,
    retry_policy: RetryPolicy | None = None,
    run_id: str | None = None,
    progress_callback: ProgressCallback | None = None,
) -> SoundEffectsBuildResult:
    voiceover_durations = None
    if not dry_run:
        voiceover_durations = refresh_voiceover_timing_cache(video_dir, require_complete=True)
    full_plan = plan_generation(
        video_dir,
        include_existing=not force,
        voiceover_durations=voiceover_durations,
    )
    sfx_jobs = full_plan.jobs_for(AssetType.SFX)
    if not dry_run:
        sfx_jobs = _resolve_sfx_timing(
            video_dir,
            sfx_jobs,
            voiceover_durations=voiceover_durations or {},
        )
    for job in sfx_jobs:
        validate_sfx_job(job)

    plan = GenerationPlan(video_dir=full_plan.video_dir, jobs=sfx_jobs)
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
                validate_sfx_output(result.job)

    return SoundEffectsBuildResult(plan=plan, run=run)


def _resolve_sfx_timing(
    video_dir: Path,
    jobs: list,
    *,
    voiceover_durations: dict[str, float],
) -> list:
    if not jobs:
        return jobs
    windows = visual_clip_windows(
        video_dir,
        voiceover_durations,
        purpose="sound effect",
    )
    return [_resolve_sfx_job_timing(job, windows) for job in jobs]


def _resolve_sfx_job_timing(
    job,
    windows: dict[str, tuple[float, float]],
):
    start_clip_id = job.params.get("start_clip_id")
    if not start_clip_id:
        raise ValueError(
            f"sound effect job {job.scene_id!r} requires start_clip_id for visual clip timing"
        )

    end_clip_id = job.params.get("end_clip_id") or start_clip_id
    start_window = windows.get(start_clip_id)
    end_window = windows.get(end_clip_id)
    if start_window is None:
        raise ValueError(
            f"sound effect job {job.scene_id!r} references unknown start_clip_id {start_clip_id!r}"
        )
    if end_window is None:
        raise ValueError(
            f"sound effect job {job.scene_id!r} references unknown end_clip_id {end_clip_id!r}"
        )
    if end_window[0] < start_window[0]:
        raise ValueError(
            f"sound effect job {job.scene_id!r} ends before it starts: "
            f"{start_clip_id!r} -> {end_clip_id!r}"
        )
    duration_sec = round(end_window[0] + end_window[1] - start_window[0], 2)
    params = {
        **job.params,
        "start_sec": start_window[0],
        "duration_sec": _provider_sfx_generation_duration(job.provider, duration_sec),
        "timing_source": "measured_visual_clip",
    }
    return replace(job, params=params)


def _provider_sfx_generation_duration(
    provider: str | None,
    duration_sec: object,
) -> float:
    duration = float(duration_sec)
    if provider != "elevenlabs_sfx":
        return duration
    return min(
        ELEVENLABS_SFX_MAX_DURATION_SEC,
        max(ELEVENLABS_SFX_MIN_DURATION_SEC, duration),
    )
