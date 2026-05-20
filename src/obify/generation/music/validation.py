from __future__ import annotations

from obify.generation.models import AssetType, GenerationJob


class MusicValidationError(ValueError):
    """Raised when a generated music job or output is invalid."""


def validate_music_job(job: GenerationJob) -> None:
    if job.asset_type != AssetType.MUSIC:
        raise MusicValidationError(f"expected music job, got {job.asset_type.value}")
    if not job.output_path.name:
        raise MusicValidationError("music output path is required")
    if not job.prompt or not job.prompt.strip():
        raise MusicValidationError(f"music job {job.scene_id!r} requires generation.prompt")


def validate_music_output(job: GenerationJob) -> None:
    if not job.output_path.exists():
        raise MusicValidationError(f"music output missing: {job.output_path}")
    if not job.output_path.is_file():
        raise MusicValidationError(f"music output is not a file: {job.output_path}")
    if job.output_path.stat().st_size <= 0:
        raise MusicValidationError(f"music output is empty: {job.output_path}")
