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
from obify.generation.errors import GenerationExecutionError, RetryableProviderError
from obify.generation.jobs import GenerationJobResult, GenerationRunResult
from obify.generation.models import AssetType, GenerationJob, GenerationPlan, JobStatus
from obify.generation.providers import ProviderRegistry
from obify.generation.providers.base import ProgressCallback, emit_progress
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
    progress_callback: ProgressCallback | None = None,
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
            _emit_job_event(
                progress_callback,
                job,
                "job_start",
                run_id=run_id,
                input_hash=input_hash,
            )
            write_cached_request(
                request_path(plan.video_dir, job),
                build_cached_request(job, video_dir=plan.video_dir, run_id=run_id),
            )

            provider_job_id = None
            provider_metadata = None
            error = None
            attempts = 0
            reuse_source = _reuse_source_path(job)
            if reuse_source is not None:
                try:
                    job.output_path.parent.mkdir(parents=True, exist_ok=True)
                    copy2(reuse_source, job.output_path)
                    status = JobStatus.CACHED
                    _emit_job_event(progress_callback, job, "job_cached", source="reuse")
                except Exception as exc:
                    status = JobStatus.FAILED
                    error = f"{type(exc).__name__}: {exc}"
                    attempts = 1
                    _emit_job_event(progress_callback, job, "job_failed", error=error)
            elif job.output_path.exists() and not force:
                status = JobStatus.SKIPPED
                _emit_job_event(progress_callback, job, "job_skipped", reason="output_exists")
            elif not force and cached_result_matches(plan.video_dir, job, input_hash=input_hash):
                status = JobStatus.CACHED
                _emit_job_event(progress_callback, job, "job_cached", source="cache")
            elif providers is not None and not (provider_override or job.provider):
                status = JobStatus.PENDING
                _emit_job_event(progress_callback, job, "job_pending", reason="missing_provider")
            elif providers is None:
                status = JobStatus.PENDING
                _emit_job_event(progress_callback, job, "job_pending", reason="providers_unavailable")
            else:
                try:
                    attempts, provider_result = _execute_provider_with_retries(
                        providers,
                        job,
                        provider_override=provider_override,
                        retry_policy=retry_policy,
                        progress_callback=progress_callback,
                    )
                    provider_job_id = provider_result.provider_job_id
                    provider_metadata = provider_result.metadata
                    status = JobStatus.SUCCEEDED
                    _emit_job_event(
                        progress_callback,
                        job,
                        "job_succeeded",
                        attempts=attempts,
                        provider_job_id=provider_job_id,
                    )
                except Exception as exc:
                    status = JobStatus.FAILED
                    error = f"{type(exc).__name__}: {exc}"
                    attempts = max(attempts, getattr(exc, "attempts", 1))
                    _emit_job_event(
                        progress_callback,
                        job,
                        "job_failed",
                        attempts=attempts,
                        error=error,
                    )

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
                job_result := GenerationJobResult(
                    job=job,
                    status=status,
                    input_hash=input_hash,
                    error=error,
                    attempts=attempts,
                    provider_job_id=provider_job_id,
                    provider_metadata=provider_metadata,
                )
            )
            if status == JobStatus.FAILED:
                raise GenerationExecutionError(_failed_job_message(job_result))

    return GenerationRunResult(results=results)


def _failed_job_message(result: GenerationJobResult) -> str:
    job = result.job
    detail = f": {result.error}" if result.error else ""
    return (
        f"generation failed for {job.scene_id} "
        f"{job.asset_type.value} at {job.output_path}{detail}"
    )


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
    progress_callback: ProgressCallback | None = None,
):
    provider = providers.provider_for(job, override=provider_override)
    if job.asset_type == AssetType.STILL:
        return provider.generate_image(job, progress_callback=progress_callback)
    if job.asset_type in {AssetType.MOTION, AssetType.VIDEO}:
        return provider.generate_video(job, progress_callback=progress_callback)
    if job.asset_type == AssetType.VOICEOVER:
        return provider.generate_voiceover(job, progress_callback=progress_callback)
    if job.asset_type == AssetType.MUSIC:
        return provider.generate_music(job, progress_callback=progress_callback)
    if job.asset_type == AssetType.SFX:
        return provider.generate_sound_effect(job, progress_callback=progress_callback)
    raise ValueError(f"unsupported asset type: {job.asset_type}")


def _execute_provider_with_retries(
    providers: ProviderRegistry,
    job: GenerationJob,
    *,
    provider_override: str | None = None,
    retry_policy: RetryPolicy,
    progress_callback: ProgressCallback | None = None,
):
    max_attempts = max(1, retry_policy.max_attempts)
    for attempt in range(1, max_attempts + 1):
        _emit_job_event(
            progress_callback,
            job,
            "provider_attempt",
            attempt=attempt,
            max_attempts=max_attempts,
        )
        try:
            return attempt, _execute_provider(
                providers,
                job,
                provider_override=provider_override,
                progress_callback=progress_callback,
            )
        except RetryableProviderError as exc:
            setattr(exc, "attempts", attempt)
            if attempt >= max_attempts:
                raise
            delay = retry_policy.delay_for_attempt(attempt)
            _emit_job_event(
                progress_callback,
                job,
                "provider_retry",
                attempt=attempt,
                max_attempts=max_attempts,
                delay_sec=delay,
                error=f"{type(exc).__name__}: {exc}",
            )
            if delay > 0:
                sleep(delay)
    raise RuntimeError("retry loop exited unexpectedly")


def _emit_job_event(
    progress_callback: ProgressCallback | None,
    job: GenerationJob,
    event: str,
    **payload,
) -> None:
    emit_progress(
        progress_callback,
        {
            "event": event,
            "asset_type": job.asset_type.value,
            "scene_id": job.scene_id,
            "provider": job.provider,
            "output_path": str(job.output_path),
            **payload,
        },
    )
