from __future__ import annotations

from obify.generation.models import AssetType, GenerationJob


class SoundEffectsValidationError(ValueError):
    """Raised when a generated sound effect job or output is invalid."""


def validate_sfx_job(job: GenerationJob) -> None:
    if job.asset_type != AssetType.SFX:
        raise SoundEffectsValidationError(f"expected sfx job, got {job.asset_type.value}")
    if not job.output_path.name:
        raise SoundEffectsValidationError("sound effect output path is required")
    if not job.prompt or not job.prompt.strip():
        raise SoundEffectsValidationError(
            f"sound effect job {job.scene_id!r} requires generation.prompt"
        )
    if job.params.get("audio_layer") == "ambience":
        if not job.params.get("start_scene_id"):
            raise SoundEffectsValidationError(
                f"ambience job {job.scene_id!r} requires start_scene_id"
            )
        return
    if not job.params.get("start_clip_id"):
        raise SoundEffectsValidationError(
            f"sound effect job {job.scene_id!r} requires start_clip_id"
        )


def validate_sfx_output(job: GenerationJob) -> None:
    if not job.output_path.exists():
        raise SoundEffectsValidationError(f"sound effect output missing: {job.output_path}")
    if not job.output_path.is_file():
        raise SoundEffectsValidationError(f"sound effect output is not a file: {job.output_path}")
    if job.output_path.stat().st_size <= 0:
        raise SoundEffectsValidationError(f"sound effect output is empty: {job.output_path}")
