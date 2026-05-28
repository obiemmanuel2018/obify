from __future__ import annotations

from obify.generation.models import AssetType, GenerationJob


class MotionValidationError(ValueError):
    """Raised when a generated motion job or output is invalid."""


def validate_motion_job(job: GenerationJob) -> None:
    if job.asset_type != AssetType.MOTION:
        raise MotionValidationError(f"expected motion job, got {job.asset_type.value}")
    if not job.output_path.name:
        raise MotionValidationError("motion output path is required")
    if job.source_path is None:
        raise MotionValidationError(f"motion job {job.scene_id!r} requires a source image")
    if not job.source_path.exists():
        raise MotionValidationError(f"motion source image missing: {job.source_path}")
    if not job.params.get("clip_id"):
        raise MotionValidationError(f"motion job {job.scene_id!r} requires clip_id")
    if job.params.get("duration_sec") is None:
        raise MotionValidationError(
            f"motion job {job.scene_id!r} requires visual clip duration"
        )
    if job.params.get("timing_source") != "measured_visual_clip":
        raise MotionValidationError(
            f"motion job {job.scene_id!r} requires measured visual clip timing"
        )


def validate_motion_output(job: GenerationJob) -> None:
    if not job.output_path.exists():
        raise MotionValidationError(f"motion output missing: {job.output_path}")
    if not job.output_path.is_file():
        raise MotionValidationError(f"motion output is not a file: {job.output_path}")
    if job.output_path.stat().st_size <= 0:
        raise MotionValidationError(f"motion output is empty: {job.output_path}")
