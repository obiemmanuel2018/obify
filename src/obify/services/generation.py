from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from obify.core.settings import Settings
from obify.generation import (
    GenerationPipelineResult,
    GenerationReadinessReport,
    RetryPolicy,
    check_generation_readiness,
    estimate_plan_cost,
    generate_all_assets,
    plan_generation,
)
from obify.generation.cost import CostEstimate
from obify.generation.jobs import GenerationRunResult
from obify.generation.models import AssetType, GenerationPlan
from obify.generation.music import build_music
from obify.generation.motion import build_motion
from obify.generation.providers import build_provider_registry
from obify.generation.runner import RetryPolicy as RunnerRetryPolicy
from obify.generation.sfx import build_sound_effects
from obify.generation.stills import build_stills
from obify.generation.video import build_video
from obify.generation.voiceover import build_voiceovers
from obify.services.projects import resolve_video_path

GenerationStage = Literal["all", "voiceover", "stills", "motion", "video", "music", "sfx"]


@dataclass(frozen=True)
class GenerationPlanningResult:
    video_dir: Path
    plan: GenerationPlan
    estimate: CostEstimate


@dataclass(frozen=True)
class GenerationReadinessResult:
    video_dir: Path
    report: GenerationReadinessReport


@dataclass(frozen=True)
class GenerationExecutionResult:
    video_dir: Path
    stage: GenerationStage
    dry_run: bool
    estimate: CostEstimate
    readiness: GenerationReadinessReport | None
    result: GenerationPipelineResult | GenerationRunResult


def plan_generation_assets(
    project: Path,
    *,
    settings: Settings,
    force: bool = False,
) -> GenerationPlanningResult:
    video_dir = _resolve_generation_project(project, settings=settings)
    plan = plan_generation(video_dir, include_existing=not force)
    estimate = estimate_plan_cost(plan)
    return GenerationPlanningResult(video_dir=video_dir, plan=plan, estimate=estimate)


def inspect_generation_readiness(
    project: Path,
    *,
    settings: Settings,
    force: bool = False,
    provider_override: str | None = None,
) -> GenerationReadinessResult:
    video_dir = _resolve_generation_project(project, settings=settings)
    providers = _generation_provider_registry(settings, provider_override=provider_override)
    report = check_generation_readiness(
        video_dir,
        settings=settings,
        providers=providers,
        provider_override=provider_override,
        force=force,
    )
    return GenerationReadinessResult(video_dir=video_dir, report=report)


def estimate_generation_cost(
    project: Path,
    *,
    settings: Settings,
    force: bool = False,
) -> GenerationPlanningResult:
    return plan_generation_assets(project, settings=settings, force=force)


def generate_assets(
    project: Path,
    *,
    settings: Settings,
    stage: GenerationStage = "all",
    force: bool = False,
    dry_run: bool = False,
    provider_override: str | None = None,
    max_cost_usd: float | None = None,
    retry_attempts: int | None = None,
    retry_delay: float | None = None,
    retry_backoff: float | None = None,
    allow_unapproved_plan: bool = False,
    confirm_paid_generation: bool = False,
) -> GenerationExecutionResult:
    video_dir = _resolve_generation_project(project, settings=settings)
    _validate_stage(stage)
    _validate_retry_options(retry_attempts, retry_delay, retry_backoff)

    providers = _generation_provider_registry(settings, provider_override=provider_override)
    estimate = estimate_plan_cost(plan_generation(video_dir, include_existing=not force))
    if max_cost_usd is not None and estimate.total_usd > max_cost_usd:
        raise RuntimeError(
            f"estimated generation cost ${estimate.total_usd:.2f} exceeds "
            f"limit ${max_cost_usd:.2f}"
        )

    readiness = None
    if not dry_run:
        if not confirm_paid_generation:
            raise PermissionError(
                "generation can call paid providers; pass confirm_paid_generation=True "
                "after reviewing readiness and cost"
            )
        if not allow_unapproved_plan:
            from obify.planning import assert_manifest_from_current_plan

            assert_manifest_from_current_plan(video_dir)
        readiness = check_generation_readiness(
            video_dir,
            settings=settings,
            providers=providers,
            provider_override=provider_override,
            force=force,
        )
        if not readiness.ok:
            raise RuntimeError(_readiness_error_summary(readiness))

    retry_policy = _generation_retry_policy(
        settings,
        max_attempts=retry_attempts,
        initial_delay_sec=retry_delay,
        backoff_factor=retry_backoff,
    )
    result = _run_generation_stage(
        video_dir,
        stage=stage,
        force=force,
        dry_run=dry_run,
        providers=providers,
        provider_override=provider_override,
        max_cost_usd=max_cost_usd,
        retry_policy=retry_policy,
    )
    return GenerationExecutionResult(
        video_dir=video_dir,
        stage=stage,
        dry_run=dry_run,
        estimate=estimate,
        readiness=readiness,
        result=result,
    )


def generation_result_summary(result: GenerationPipelineResult | GenerationRunResult) -> dict:
    job_results = result.results
    return {
        "ok": result.ok,
        "total_jobs": len(job_results),
        "failed_jobs": len(result.failed),
        "status_counts": dict(sorted(Counter(item.status.value for item in job_results).items())),
        "asset_counts": dict(
            sorted(Counter(item.job.asset_type.value for item in job_results).items())
        ),
    }


def _resolve_generation_project(project: Path, *, settings: Settings) -> Path:
    video_dir = resolve_video_path(project, settings)
    manifest_path = video_dir / "manifest.yaml"
    if not manifest_path.exists():
        raise FileNotFoundError(f"manifest not found: {manifest_path}")
    return video_dir


def _run_generation_stage(
    video_dir: Path,
    *,
    stage: GenerationStage,
    force: bool,
    dry_run: bool,
    providers,
    provider_override: str | None,
    max_cost_usd: float | None,
    retry_policy: RunnerRetryPolicy,
) -> GenerationPipelineResult | GenerationRunResult:
    kwargs = {
        "force": force,
        "dry_run": dry_run,
        "providers": providers,
        "provider_override": provider_override,
        "retry_policy": retry_policy,
    }
    if stage == "all":
        return generate_all_assets(video_dir, max_cost_usd=max_cost_usd, **kwargs)
    if stage == "voiceover":
        return build_voiceovers(video_dir, **kwargs).run
    if stage == "stills":
        return build_stills(video_dir, **kwargs).run
    if stage == "motion":
        return build_motion(video_dir, **kwargs).run
    if stage == "video":
        return build_video(video_dir, **kwargs).run
    if stage == "music":
        return build_music(video_dir, **kwargs).run
    if stage == "sfx":
        return build_sound_effects(video_dir, **kwargs).run
    raise ValueError(f"unsupported generation stage: {stage}")


def _generation_provider_registry(
    settings: Settings,
    *,
    provider_override: str | None = None,
):
    return build_provider_registry(
        settings,
        include_fake=provider_override == "fake",
        include_elevenlabs=provider_override in {None, "elevenlabs"},
        include_elevenlabs_music=provider_override in {None, "elevenlabs_music"},
        include_elevenlabs_sfx=provider_override in {None, "elevenlabs_sfx"},
        include_fal=provider_override in {None, "fal"},
    )


def _generation_retry_policy(
    settings: Settings,
    *,
    max_attempts: int | None = None,
    initial_delay_sec: float | None = None,
    backoff_factor: float | None = None,
) -> RetryPolicy:
    retry = settings.generation.retry
    return RetryPolicy(
        max_attempts=max_attempts if max_attempts is not None else retry.max_attempts,
        initial_delay_sec=(
            initial_delay_sec if initial_delay_sec is not None else retry.initial_delay_sec
        ),
        backoff_factor=backoff_factor if backoff_factor is not None else retry.backoff_factor,
    )


def _validate_stage(stage: str) -> None:
    if stage not in {"all", "voiceover", "stills", "motion", "video", "music", "sfx"}:
        raise ValueError(f"unsupported generation stage: {stage}")


def _validate_retry_options(
    retry_attempts: int | None,
    retry_delay: float | None,
    retry_backoff: float | None,
) -> None:
    if retry_attempts is not None and retry_attempts < 1:
        raise ValueError("retry_attempts must be at least 1")
    if retry_delay is not None and retry_delay < 0:
        raise ValueError("retry_delay must be at least 0")
    if retry_backoff is not None and retry_backoff < 1:
        raise ValueError("retry_backoff must be at least 1")


def _readiness_error_summary(report: GenerationReadinessReport) -> str:
    first = report.errors[0].message if report.errors else "unknown readiness error"
    suffix = f" (+{len(report.errors) - 1} more)" if len(report.errors) > 1 else ""
    return f"generation readiness failed: {first}{suffix}"
