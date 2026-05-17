from __future__ import annotations

from pathlib import Path

from obify.generation.models import AssetType, GenerationPlan, JobStatus
from obify.generation.planner import plan_generation
from obify.generation.providers import ProviderRegistry
from obify.generation.qa import inspect_generated_output
from obify.generation.runner import run_generation_plan
from obify.generation.stills.models import StillsBuildResult
from obify.generation.stills.validation import validate_still_job, validate_still_output


def build_stills(
    video_dir: Path,
    *,
    force: bool = False,
    dry_run: bool = False,
    providers: ProviderRegistry | None = None,
    provider_override: str | None = None,
) -> StillsBuildResult:
    full_plan = plan_generation(video_dir, include_existing=not force)
    still_jobs = full_plan.jobs_for(AssetType.STILL)
    for job in still_jobs:
        validate_still_job(job)

    plan = GenerationPlan(video_dir=full_plan.video_dir, jobs=still_jobs)
    run = run_generation_plan(
        plan,
        force=force,
        dry_run=dry_run,
        providers=providers,
        provider_override=provider_override,
    )

    if not dry_run:
        for result in run.results:
            if result.status in {JobStatus.SUCCEEDED, JobStatus.CACHED, JobStatus.SKIPPED}:
                inspect_generated_output(result.job)
                validate_still_output(result.job)

    return StillsBuildResult(plan=plan, run=run)
