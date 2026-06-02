from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from obify.core.characters import (
    character_approved_output,
    character_reference_prompt,
    load_character_registry,
    mark_character_reference_approved,
)
from obify.generation.jobs import GenerationRunResult
from obify.generation.models import AssetType, GenerationJob, GenerationPlan, JobStatus
from obify.generation.providers import ProviderRegistry
from obify.generation.providers.base import ProgressCallback
from obify.generation.runner import RetryPolicy, run_generation_plan


@dataclass(frozen=True)
class CharacterReferenceBuildResult:
    plan: GenerationPlan
    run: GenerationRunResult


def build_character_references(
    video_dir: Path,
    *,
    force: bool = False,
    dry_run: bool = False,
    providers: ProviderRegistry | None = None,
    provider_override: str | None = None,
    retry_policy: RetryPolicy | None = None,
    run_id: str | None = None,
    progress_callback: ProgressCallback | None = None,
) -> CharacterReferenceBuildResult:
    plan = plan_character_reference_generation(video_dir, include_existing=not force)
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
        for item in run.results:
            character_id = item.job.params.get("character_id")
            if not isinstance(character_id, str) or item.status == JobStatus.FAILED:
                continue
            mark_character_reference_approved(
                video_dir,
                character_id,
                reference_path=item.job.output_path,
            )
    return CharacterReferenceBuildResult(plan=plan, run=run)


def plan_character_reference_generation(
    video_dir: Path,
    *,
    include_existing: bool = True,
) -> GenerationPlan:
    registry = load_character_registry(video_dir)
    jobs: list[GenerationJob] = []
    for character in registry.characters:
        output = character_approved_output(video_dir, character.id)
        if include_existing and output.exists():
            status = JobStatus.SKIPPED
            reason = "approved reference already exists"
        else:
            status = JobStatus.PENDING
            reason = "approved reference missing"
        jobs.append(
            GenerationJob(
                scene_id=f"character-{character.id}",
                asset_type=AssetType.STILL,
                output_path=output,
                prompt=character_reference_prompt(character),
                status=status,
                reason=reason,
                params={
                    "character_reference_approved": True,
                    "character_id": character.id,
                    "size": "square_hd",
                },
            )
        )
    return GenerationPlan(video_dir=Path(video_dir), jobs=jobs)
