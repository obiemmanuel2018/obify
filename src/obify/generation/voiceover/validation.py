from __future__ import annotations

from obify.generation.models import AssetType, GenerationJob


class VoiceoverValidationError(ValueError):
    """Raised when a generated voiceover job or output is invalid."""


def validate_voiceover_job(job: GenerationJob) -> None:
    if job.asset_type != AssetType.VOICEOVER:
        raise VoiceoverValidationError(f"expected voiceover job, got {job.asset_type.value}")
    if not job.output_path.name:
        raise VoiceoverValidationError("voiceover output path is required")
    if not job.prompt or not job.prompt.strip():
        raise VoiceoverValidationError(
            f"voiceover job {job.scene_id!r} requires generation.text"
        )


def validate_voiceover_output(job: GenerationJob) -> None:
    if not job.output_path.exists():
        raise VoiceoverValidationError(f"voiceover output missing: {job.output_path}")
    if not job.output_path.is_file():
        raise VoiceoverValidationError(f"voiceover output is not a file: {job.output_path}")
    if job.output_path.stat().st_size <= 0:
        raise VoiceoverValidationError(f"voiceover output is empty: {job.output_path}")
