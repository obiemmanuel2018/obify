from __future__ import annotations

from pathlib import Path

from obify.generation.models import AssetType, GenerationPlan, JobStatus
from obify.generation.planner import plan_generation
from obify.generation.providers import ProviderRegistry
from obify.generation.providers.base import ProgressCallback
from obify.generation.qa import inspect_generated_output
from obify.generation.runner import RetryPolicy, run_generation_plan
from obify.generation.sfx.models import SoundEffectsBuildResult
from obify.generation.sfx.validation import validate_sfx_job, validate_sfx_output
from obify.generation.timing import refresh_voiceover_timing_cache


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
