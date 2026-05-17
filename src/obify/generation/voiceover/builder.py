from __future__ import annotations

from pathlib import Path

from obify.generation.models import AssetType, GenerationPlan, JobStatus
from obify.generation.planner import plan_generation
from obify.generation.providers import ProviderRegistry
from obify.generation.qa import inspect_generated_output
from obify.generation.runner import run_generation_plan
from obify.generation.voiceover.models import VoiceoverBuildResult
from obify.generation.voiceover.validation import (
    validate_voiceover_job,
    validate_voiceover_output,
)


def build_voiceovers(
    video_dir: Path,
    *,
    force: bool = False,
    dry_run: bool = False,
    providers: ProviderRegistry | None = None,
    provider_override: str | None = None,
) -> VoiceoverBuildResult:
    full_plan = plan_generation(video_dir, include_existing=not force)
    voiceover_jobs = full_plan.jobs_for(AssetType.VOICEOVER)
    for job in voiceover_jobs:
        validate_voiceover_job(job)

    plan = GenerationPlan(video_dir=full_plan.video_dir, jobs=voiceover_jobs)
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
                validate_voiceover_output(result.job)

    return VoiceoverBuildResult(plan=plan, run=run)
