from __future__ import annotations

from obify.generation.cache import (
    build_cached_request,
    build_cached_result,
    cached_result_matches,
    generation_input_hash,
    request_path,
    result_path,
    write_cached_request,
    write_cached_result,
)
from obify.generation.jobs import GenerationJobResult, GenerationRunResult
from obify.generation.models import AssetType, GenerationJob, GenerationPlan, JobStatus
from obify.generation.providers import ProviderRegistry
from obify.orchestration.locks import file_lock


def run_generation_plan(
    plan: GenerationPlan,
    *,
    force: bool = False,
    dry_run: bool = False,
    providers: ProviderRegistry | None = None,
    provider_override: str | None = None,
) -> GenerationRunResult:
    results: list[GenerationJobResult] = []
    lock_path = plan.video_dir / "cache" / "generation" / ".lock"

    if dry_run:
        for job in plan.jobs:
            status = _planned_status(plan, job, force=force)
            results.append(
                GenerationJobResult(
                    job=job,
                    status=status,
                    input_hash=generation_input_hash(job, video_dir=plan.video_dir),
                )
            )
        return GenerationRunResult(results=results)

    with file_lock(lock_path):
        for job in plan.jobs:
            input_hash = generation_input_hash(job, video_dir=plan.video_dir)
            write_cached_request(
                request_path(plan.video_dir, job),
                build_cached_request(job, video_dir=plan.video_dir),
            )

            provider_job_id = None
            error = None
            if job.output_path.exists() and not force:
                status = JobStatus.SKIPPED
            elif not force and cached_result_matches(plan.video_dir, job, input_hash=input_hash):
                status = JobStatus.CACHED
            elif providers is None:
                status = JobStatus.PENDING
            else:
                try:
                    provider_result = _execute_provider(
                        providers,
                        job,
                        provider_override=provider_override,
                    )
                    provider_job_id = provider_result.provider_job_id
                    status = JobStatus.SUCCEEDED
                except Exception as exc:
                    status = JobStatus.FAILED
                    error = f"{type(exc).__name__}: {exc}"

            write_cached_result(
                result_path(plan.video_dir, job),
                build_cached_result(
                    job,
                    video_dir=plan.video_dir,
                    input_hash=input_hash,
                    status=status,
                    provider_job_id=provider_job_id,
                    error=error,
                ),
            )
            results.append(
                GenerationJobResult(
                    job=job,
                    status=status,
                    input_hash=input_hash,
                    error=error,
                )
            )

    return GenerationRunResult(results=results)


def _planned_status(plan: GenerationPlan, job, *, force: bool) -> JobStatus:
    input_hash = generation_input_hash(job, video_dir=plan.video_dir)
    if job.output_path.exists() and not force:
        return JobStatus.SKIPPED
    if not force and cached_result_matches(plan.video_dir, job, input_hash=input_hash):
        return JobStatus.CACHED
    return JobStatus.PENDING


def _execute_provider(
    providers: ProviderRegistry,
    job: GenerationJob,
    *,
    provider_override: str | None = None,
):
    provider = providers.provider_for(job, override=provider_override)
    if job.asset_type == AssetType.STILL:
        return provider.generate_image(job)
    if job.asset_type == AssetType.MOTION:
        return provider.generate_video(job)
    if job.asset_type == AssetType.VOICEOVER:
        return provider.generate_voiceover(job)
    raise ValueError(f"unsupported asset type: {job.asset_type}")
