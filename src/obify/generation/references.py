from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from obify.core.characters import (
    character_candidate_output,
    character_reference_prompt,
    load_character_registry,
)
from obify.generation.jobs import GenerationRunResult
from obify.generation.models import AssetType, GenerationJob, GenerationPlan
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
    return CharacterReferenceBuildResult(plan=plan, run=run)


def plan_character_reference_generation(
    video_dir: Path,
    *,
    include_existing: bool = True,
) -> GenerationPlan:
    registry = load_character_registry(video_dir)
    jobs: list[GenerationJob] = []
    for character in registry.characters:
        output = character_candidate_output(video_dir, character.id)
        if include_existing and output.exists():
            from obify.generation.models import JobStatus

            status = JobStatus.SKIPPED
            reason = "candidate reference already exists"
        else:
            from obify.generation.models import JobStatus

            status = JobStatus.PENDING
            reason = "candidate reference missing"
        jobs.append(
            GenerationJob(
                scene_id=f"character-{character.id}",
                asset_type=AssetType.STILL,
                output_path=output,
                prompt=character_reference_prompt(character),
                status=status,
                reason=reason,
                params={
                    "character_reference_candidate": True,
                    "character_id": character.id,
                    "size": "square_hd",
                },
            )
        )
    return GenerationPlan(video_dir=Path(video_dir), jobs=jobs)
