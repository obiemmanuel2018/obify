from __future__ import annotations

from pathlib import Path

from obify.generation.cache import write_generation_summary
from obify.generation.cost import estimate_plan_cost
from obify.generation.errors import GenerationCostError
from obify.generation.jobs import GenerationPipelineResult, GenerationStageResult
from obify.generation.models import JobStatus
from obify.generation.motion import build_motion
from obify.generation.planner import plan_generation
from obify.generation.providers import ProviderRegistry
from obify.generation.stills import build_stills
from obify.generation.voiceover import build_voiceovers


def generate_all_assets(
    video_dir: Path,
    *,
    force: bool = False,
    dry_run: bool = False,
    providers: ProviderRegistry | None = None,
    provider_override: str | None = None,
    max_cost_usd: float | None = None,
) -> GenerationPipelineResult:
    stages: list[GenerationStageResult] = []
    if max_cost_usd is not None:
        estimate = estimate_plan_cost(plan_generation(video_dir, include_existing=not force))
        if estimate.total_usd > max_cost_usd:
            raise GenerationCostError(
                f"estimated generation cost ${estimate.total_usd:.2f} exceeds "
                f"limit ${max_cost_usd:.2f}"
            )

    voiceovers = build_voiceovers(
        video_dir,
        force=force,
        dry_run=dry_run,
        providers=providers,
        provider_override=provider_override,
    )
    stages.append(GenerationStageResult(name="voiceover", run=voiceovers.run))
    if voiceovers.run.failed:
        return _finish(video_dir, GenerationPipelineResult(stages=stages), dry_run=dry_run)

    stills = build_stills(
        video_dir,
        force=force,
        dry_run=dry_run,
        providers=providers,
        provider_override=provider_override,
    )
    stages.append(GenerationStageResult(name="stills", run=stills.run))
    if stills.run.failed:
        return _finish(video_dir, GenerationPipelineResult(stages=stages), dry_run=dry_run)

    motion = build_motion(
        video_dir,
        force=force,
        dry_run=dry_run,
        providers=providers,
        provider_override=provider_override,
    )
    stages.append(GenerationStageResult(name="motion", run=motion.run))

    return _finish(video_dir, GenerationPipelineResult(stages=stages), dry_run=dry_run)


def _finish(
    video_dir: Path,
    result: GenerationPipelineResult,
    *,
    dry_run: bool,
) -> GenerationPipelineResult:
    if not dry_run:
        write_generation_summary(video_dir, _summary_payload(result))
    return result


def _summary_payload(result: GenerationPipelineResult) -> dict:
    counts = {status.value: 0 for status in JobStatus}
    outputs: list[dict[str, str]] = []
    for item in result.results:
        counts[item.status.value] += 1
        outputs.append(
            {
                "asset_type": item.job.asset_type.value,
                "scene_id": item.job.scene_id,
                "status": item.status.value,
                "output_path": str(item.job.output_path),
            }
        )
    return {
        "version": 1,
        "ok": result.ok,
        "total_jobs": len(result.results),
        "counts": counts,
        "outputs": outputs,
    }
