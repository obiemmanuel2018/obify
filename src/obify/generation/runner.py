from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from shutil import copy2
from time import sleep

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
from obify.generation.errors import RetryableProviderError
from obify.generation.jobs import GenerationJobResult, GenerationRunResult
from obify.generation.models import AssetType, GenerationJob, GenerationPlan, JobStatus
from obify.generation.providers import ProviderRegistry
from obify.orchestration.locks import file_lock


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    initial_delay_sec: float = 1.0
    backoff_factor: float = 2.0

    def delay_for_attempt(self, attempt: int) -> float:
        return self.initial_delay_sec * (self.backoff_factor ** max(0, attempt - 1))


def run_generation_plan(
    plan: GenerationPlan,
    *,
    force: bool = False,
    dry_run: bool = False,
    providers: ProviderRegistry | None = None,
    provider_override: str | None = None,
    retry_policy: RetryPolicy | None = None,
    run_id: str | None = None,
) -> GenerationRunResult:
    retry_policy = retry_policy or RetryPolicy()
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
                    attempts=0,
                    provider_job_id=None,
                )
            )
        return GenerationRunResult(results=results)

    with file_lock(lock_path):
        for job in plan.jobs:
            input_hash = generation_input_hash(job, video_dir=plan.video_dir)
            write_cached_request(
                request_path(plan.video_dir, job),
                build_cached_request(job, video_dir=plan.video_dir, run_id=run_id),
            )

            provider_job_id = None
            error = None
            attempts = 0
            reuse_source = _reuse_source_path(job)
            if reuse_source is not None:
                try:
                    job.output_path.parent.mkdir(parents=True, exist_ok=True)
                    copy2(reuse_source, job.output_path)
                    status = JobStatus.CACHED
                except Exception as exc:
                    status = JobStatus.FAILED
                    error = f"{type(exc).__name__}: {exc}"
                    attempts = 1
            elif job.output_path.exists() and not force:
                status = JobStatus.SKIPPED
            elif not force and cached_result_matches(plan.video_dir, job, input_hash=input_hash):
                status = JobStatus.CACHED
            elif providers is not None and not (provider_override or job.provider):
                status = JobStatus.PENDING
            elif providers is None:
                status = JobStatus.PENDING
            else:
                try:
                    attempts, provider_result = _execute_provider_with_retries(
                        providers,
                        job,
                        provider_override=provider_override,
                        retry_policy=retry_policy,
                    )
                    provider_job_id = provider_result.provider_job_id
                    status = JobStatus.SUCCEEDED
                except Exception as exc:
                    status = JobStatus.FAILED
                    error = f"{type(exc).__name__}: {exc}"
                    attempts = max(attempts, getattr(exc, "attempts", 1))

            write_cached_result(
                result_path(plan.video_dir, job),
                build_cached_result(
                    job,
                    video_dir=plan.video_dir,
                    input_hash=input_hash,
                    status=status,
                    provider_job_id=provider_job_id,
                    error=error,
                    attempts=attempts,
                    run_id=run_id,
                ),
            )
            results.append(
                GenerationJobResult(
                    job=job,
                    status=status,
                    input_hash=input_hash,
                    error=error,
                    attempts=attempts,
                    provider_job_id=provider_job_id,
                )
            )

    return GenerationRunResult(results=results)


def _planned_status(plan: GenerationPlan, job, *, force: bool) -> JobStatus:
    if _reuse_source_path(job) is not None:
        return JobStatus.CACHED
    input_hash = generation_input_hash(job, video_dir=plan.video_dir)
    if job.output_path.exists() and not force:
        return JobStatus.SKIPPED
    if not force and cached_result_matches(plan.video_dir, job, input_hash=input_hash):
        return JobStatus.CACHED
    return JobStatus.PENDING


def _reuse_source_path(job: GenerationJob) -> Path | None:
    raw = job.params.get("reuse_from_output_path")
    if not isinstance(raw, str) or not raw.strip():
        return None
    return Path(raw)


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
    if job.asset_type == AssetType.MUSIC:
        return provider.generate_music(job)
    if job.asset_type == AssetType.SFX:
        return provider.generate_sound_effect(job)
    raise ValueError(f"unsupported asset type: {job.asset_type}")


def _execute_provider_with_retries(
    providers: ProviderRegistry,
    job: GenerationJob,
    *,
    provider_override: str | None = None,
    retry_policy: RetryPolicy,
):
    max_attempts = max(1, retry_policy.max_attempts)
    for attempt in range(1, max_attempts + 1):
        try:
            return attempt, _execute_provider(
                providers,
                job,
                provider_override=provider_override,
            )
        except RetryableProviderError as exc:
            setattr(exc, "attempts", attempt)
            if attempt >= max_attempts:
                raise
            delay = retry_policy.delay_for_attempt(attempt)
            if delay > 0:
                sleep(delay)
    raise RuntimeError("retry loop exited unexpectedly")
