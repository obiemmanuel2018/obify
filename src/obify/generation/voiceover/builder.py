from __future__ import annotations

from pathlib import Path

from obify.generation.models import AssetType, GenerationPlan, JobStatus
from obify.generation.planner import plan_generation
from obify.generation.providers import ProviderRegistry
from obify.generation.providers.base import ProgressCallback
from obify.generation.qa import inspect_generated_output
from obify.generation.runner import RetryPolicy, run_generation_plan
from obify.generation.timing import (
    VoiceoverTimingEntry,
    probe_media_duration_sec,
    write_voiceover_timing_cache,
)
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
    retry_policy: RetryPolicy | None = None,
    run_id: str | None = None,
    progress_callback: ProgressCallback | None = None,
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
        retry_policy=retry_policy,
        run_id=run_id,
        progress_callback=progress_callback,
    )

    if not dry_run:
        for result in run.results:
            if result.status in {JobStatus.SUCCEEDED, JobStatus.CACHED, JobStatus.SKIPPED}:
                inspect_generated_output(result.job)
                validate_voiceover_output(result.job)
        _write_voiceover_timing_cache(video_dir, run.results)

    return VoiceoverBuildResult(plan=plan, run=run)


def _write_voiceover_timing_cache(video_dir: Path, results) -> None:
    entries: list[VoiceoverTimingEntry] = []
    for result in results:
        if result.status not in {JobStatus.SUCCEEDED, JobStatus.CACHED, JobStatus.SKIPPED}:
            return
        try:
            duration_sec = probe_media_duration_sec(result.job.output_path)
        except Exception:
            return
        entries.append(
            VoiceoverTimingEntry(
                scene_id=result.job.scene_id,
                voiceover=_relative_to(video_dir, result.job.output_path),
                duration_sec=duration_sec,
            )
        )
    if entries:
        write_voiceover_timing_cache(video_dir, entries)


def _relative_to(base: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except ValueError:
        return str(path)
