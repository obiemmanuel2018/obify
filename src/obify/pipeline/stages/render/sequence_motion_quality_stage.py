from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from pathlib import Path
import subprocess
from typing import Any

from obify.domain import AssetRef, SequenceQualityPlan
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.quality.continuity_proof import build_continuity_proof_report
from obify.quality.sequence_review import SequenceReviewer, UnavailableSequenceReviewer


@dataclass(frozen=True)
class SequenceMotionQualityStage:
    """Inspect first/middle/final motion frames at linked shot boundaries."""

    reviewer: SequenceReviewer = UnavailableSequenceReviewer()
    ffmpeg_exe: str = "ffmpeg"
    name: str = "sequence_motion_quality"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if not _enabled(context.settings):
            return state
        if state.sequence_plan is None or state.motion is None:
            return state
        clips = {clip.clip_id: clip for clip in state.motion.clips if clip.status == "rendered"}
        if not clips:
            return state
        existing = state.sequence_quality or SequenceQualityPlan()
        decisions = list(existing.decisions)
        degraded = existing.status == "degraded"
        checked = 0
        frame_manifest: dict[str, tuple[str, ...]] = {}
        for sequence in state.sequence_plan.sequences:
            for shot in sequence.shots:
                if not shot.predecessor_clip_id:
                    continue
                previous = clips.get(shot.predecessor_clip_id)
                current = clips.get(shot.clip_id)
                if previous is None or current is None:
                    continue
                previous_frames = _sample_frames(
                    context,
                    clip_id=previous.clip_id,
                    video=context.project.resolve(previous.output_path),
                    duration=previous.duration_sec,
                    ffmpeg_exe=self.ffmpeg_exe,
                )
                current_frames = _sample_frames(
                    context,
                    clip_id=current.clip_id,
                    video=context.project.resolve(current.output_path),
                    duration=current.duration_sec,
                    ffmpeg_exe=self.ffmpeg_exe,
                )
                if len(previous_frames) != 3 or len(current_frames) != 3:
                    degraded = True
                    continue
                frame_manifest[previous.clip_id] = previous_frames
                frame_manifest[current.clip_id] = current_frames
                decision = self.reviewer.review_transition(
                    sequence_id=sequence.sequence_id,
                    shot=shot,
                    previous_asset=AssetRef(
                        asset_id=shot.predecessor_request_id or previous.clip_id,
                        kind="image",
                        path=previous_frames[-1],
                    ),
                    current_asset=AssetRef(
                        asset_id=shot.request_id,
                        kind="image",
                        path=current_frames[0],
                    ),
                    reference_paths=(
                        previous_frames[0],
                        previous_frames[1],
                        current_frames[1],
                        current_frames[2],
                    ),
                    attempt=1,
                )
                decision = replace(
                    decision,
                    metadata={
                        **decision.metadata,
                        "review_kind": "motion_boundary",
                        "previous_frames": previous_frames,
                        "current_frames": current_frames,
                    },
                )
                decisions.append(decision)
                checked += 1
                if decision.status != "approved":
                    degraded = True
        plan = replace(
            existing,
            decisions=tuple(decisions),
            status="degraded" if degraded else "ready",
            metadata={
                **existing.metadata,
                "motion_boundary_review_count": checked,
                "motion_frame_manifest": frame_manifest,
                "motion_reviewer": self.reviewer.name,
            },
        )
        updated = state.with_sequence_quality(plan).with_artifact("sequence_quality", asdict(plan))
        proof = build_continuity_proof_report(updated)
        context.manifests.write_json(context.cache.plan_artifact("sequence-quality-plan"), plan)
        context.manifests.write_json(context.cache.plan_artifact("continuity-proof"), proof)
        return updated.with_artifact("continuity_proof", proof)


def _enabled(settings: dict[str, Any]) -> bool:
    quality = settings.get("quality")
    quality = quality if isinstance(quality, dict) else {}
    raw = quality.get("sequence_continuity")
    raw = raw if isinstance(raw, dict) else {}
    return raw.get("enabled") is True


def _sample_frames(
    context: PipelineContext,
    *,
    clip_id: str,
    video: Path,
    duration: float,
    ffmpeg_exe: str,
) -> tuple[str, ...]:
    if not video.exists() or video.stat().st_size <= 0:
        return ()
    times = (0.0, max(0.0, duration * 0.5), max(0.0, duration - 0.08))
    labels = ("first", "middle", "final")
    outputs: list[str] = []
    for label, timestamp in zip(labels, times):
        output = context.project.cache_path("motion", "sequence-frames", f"{clip_id}.{label}.png")
        output.parent.mkdir(parents=True, exist_ok=True)
        try:
            result = subprocess.run(
                [
                    ffmpeg_exe,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-ss",
                    f"{timestamp:.3f}",
                    "-i",
                    str(video),
                    "-frames:v",
                    "1",
                    "-y",
                    str(output),
                ],
                capture_output=True,
                timeout=60,
            )
        except (OSError, subprocess.SubprocessError):
            return ()
        if result.returncode != 0 or not output.exists() or output.stat().st_size <= 0:
            return ()
        outputs.append(output.as_posix())
    return tuple(outputs)
