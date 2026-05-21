from __future__ import annotations

from obify.generation.models import AssetType, GenerationJob
from obify.core.characters import CharacterRegistryError, assert_character_lock_ready, CharacterLockContext


class StillValidationError(ValueError):
    """Raised when a generated still job or output is invalid."""


def validate_still_job(job: GenerationJob) -> None:
    if job.asset_type != AssetType.STILL:
        raise StillValidationError(f"expected still job, got {job.asset_type.value}")
    if not job.output_path.name:
        raise StillValidationError("still output path is required")
    if not job.prompt or not job.prompt.strip():
        raise StillValidationError(f"still job {job.scene_id!r} requires generation.prompt")


def validate_still_output(job: GenerationJob) -> None:
    if not job.output_path.exists():
        raise StillValidationError(f"still output missing: {job.output_path}")
    if not job.output_path.is_file():
        raise StillValidationError(f"still output is not a file: {job.output_path}")
    if job.output_path.stat().st_size <= 0:
        raise StillValidationError(f"still output is empty: {job.output_path}")


def validate_still_character_lock(job: GenerationJob) -> None:
    character_ids = tuple(job.params.get("characters") or ())
    if not character_ids:
        return
    context = CharacterLockContext(
        character_ids=character_ids,
        lock_strength=job.params.get("character_lock_strength"),
        reference_images=tuple(job.params.get("character_reference_images") or ()),
        approved=bool(job.params.get("character_references_approved")),
    )
    try:
        assert_character_lock_ready(job.output_path.parent, context)
    except CharacterRegistryError as exc:
        raise StillValidationError(str(exc)) from exc
