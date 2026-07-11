from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from obify.domain.motion import MotionPlan, MotionQualityReport
from obify.motion.quality import MotionQualityPolicy, inspect_motion_output
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState


class MotionQualityStageError(RuntimeError):
    """Raised when rendered motion clips are not ready for final assembly."""


@dataclass(frozen=True)
class MotionQualityStage:
    """Validate rendered motion outputs before scene render assembly."""

    enabled: bool = True
    enforce: bool = False
    ffmpeg_exe: str = "ffmpeg"
    ffprobe_exe: str = "ffprobe"
    policy: MotionQualityPolicy = MotionQualityPolicy()
    name: str = "motion_quality"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.motion is None:
            return state
        report = _build_motion_quality_report(
            context,
            state.motion,
            enabled=self.enabled,
            policy=self.policy,
            ffmpeg_exe=self.ffmpeg_exe,
            ffprobe_exe=self.ffprobe_exe,
        )
        context.manifests.write_json(context.cache.plan_artifact("motion-quality"), _report_payload(report))
        updated = state.with_motion(replace(state.motion, quality=report))
        if self.enforce and report.status == "failed":
            failed = ", ".join(report.failed_clip_ids)
            raise MotionQualityStageError(f"motion quality failed for: {failed}")
        return updated


def _build_motion_quality_report(
    context: PipelineContext,
    motion: MotionPlan,
    *,
    enabled: bool,
    policy: MotionQualityPolicy,
    ffmpeg_exe: str,
    ffprobe_exe: str,
) -> MotionQualityReport:
    rendered_clips = tuple(clip for clip in motion.clips if clip.status == "rendered")
    if not enabled:
        return MotionQualityReport(
            status="skipped",
            checked_clip_ids=(),
            metadata={"enabled": False, "rendered_clip_count": len(rendered_clips)},
        )
    if not rendered_clips:
        return MotionQualityReport(
            status="skipped",
            checked_clip_ids=(),
            metadata={"enabled": True, "rendered_clip_count": 0, "reason": "no_rendered_motion_clips"},
        )

    findings: list[dict[str, Any]] = []
    checked: list[str] = []
    failed: list[str] = []
    results_by_clip = {result.clip_id: result for result in motion.results}
    for clip in rendered_clips:
        checked.append(clip.clip_id)
        result = results_by_clip.get(clip.clip_id)
        output_path = context.project.resolve((result.output_path if result is not None else clip.output_path))
        provider_report = _provider_report_path(context, result.report_path if result is not None else None)
        inspection = inspect_motion_output(
            output_path,
            expected_duration_sec=clip.duration_sec,
            provider_report_path=provider_report,
            policy=policy,
            ffmpeg_exe=ffmpeg_exe,
            ffprobe_exe=ffprobe_exe,
        )
        findings.append(
            {
                "clip_id": clip.clip_id,
                "status": inspection.status,
                "path": context.project.relative_path(output_path),
                "duration_sec": inspection.duration_sec,
                "expected_duration_sec": clip.duration_sec,
                "width": inspection.width,
                "height": inspection.height,
                "issues": inspection.issues,
                "metadata": inspection.metadata or {},
            }
        )
        if not inspection.passed:
            failed.append(clip.clip_id)
    return MotionQualityReport(
        status="failed" if failed else "passed",
        checked_clip_ids=tuple(checked),
        failed_clip_ids=tuple(failed),
        findings=tuple(findings),
        metadata={
            "enabled": True,
            "checked_count": len(checked),
            "failed_count": len(failed),
            "passed_count": len(checked) - len(failed),
            "duration_tolerance_sec": policy.duration_tolerance_sec,
            "min_width": policy.min_width,
            "min_height": policy.min_height,
            "max_black_frame_ratio": policy.max_black_frame_ratio,
            "min_motion_mean_abs_diff": policy.min_motion_mean_abs_diff,
            "min_motion_changed_pixel_ratio": policy.min_motion_changed_pixel_ratio,
        },
    )


def _provider_report_path(context: PipelineContext, path: str | None) -> Path | None:
    if not path:
        return None
    return context.project.resolve(path)


def _report_payload(report: MotionQualityReport) -> dict[str, Any]:
    return {
        "kind": "obify.v2.motion_quality",
        "status": report.status,
        "checked_clip_ids": report.checked_clip_ids,
        "failed_clip_ids": report.failed_clip_ids,
        "findings": report.findings,
        "metadata": report.metadata,
    }
