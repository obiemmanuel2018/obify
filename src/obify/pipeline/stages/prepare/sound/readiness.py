"""Deterministic readiness checks for planned editorial audio."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, replace
from pathlib import Path

from obify.domain import AssetPlan, AssetRef
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.prepare.sound.direction_stage import available_sound_kinds, sound_timeline_mode


class AudioCueReadinessError(RuntimeError):
    """Raised when a required editorial sound cue cannot be rendered safely."""


@dataclass(frozen=True)
class AudioCueReadinessStage:
    """Require real, decodable source audio for every enabled editorial cue."""

    ffprobe_exe: str = "ffprobe"
    ffmpeg_exe: str = "ffmpeg"
    name: str = "audio_cue_readiness"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if sound_timeline_mode(context.settings) == "legacy" or state.sound_timeline is None:
            return state
        timeline = state.sound_timeline
        plan = state.assets or AssetPlan()
        assets = {asset.asset_id: asset for asset in plan.assets}
        enabled = available_sound_kinds(context.settings)
        findings: list[dict[str, object]] = []
        updated_assets: list[AssetRef] = []
        errors: list[str] = []
        for cue in timeline.cues:
            if cue.kind == "silence" or cue.kind not in enabled:
                continue
            request = next(
                (
                    item
                    for item in plan.requests
                    if item.metadata.get("sound_cue_id") == cue.cue_id
                ),
                None,
            )
            if request is None:
                errors.append(f"{cue.cue_id}: required enabled sound cue has no asset request.")
                continue
            asset = assets.get(request.request_id)
            if asset is None or asset.status == "failed" or asset.metadata.get("placeholder") is True:
                errors.append(f"{cue.cue_id}: required audio asset is missing, failed, or a placeholder.")
                continue
            inspected = _inspect_audio(
                context.project.resolve(asset.path),
                ffprobe_exe=self.ffprobe_exe,
                ffmpeg_exe=self.ffmpeg_exe,
            )
            if inspected is None:
                errors.append(f"{cue.cue_id}: audio asset is not a decodable audio stream.")
                continue
            required_duration = cue.end_sec - cue.start_sec
            actual_duration = float(inspected["duration_sec"])
            loop_allowed = cue.kind in {"music", "ambience"}
            if actual_duration + 0.01 < required_duration and not loop_allowed:
                errors.append(
                    f"{cue.cue_id}: {cue.kind} source is shorter than its approved cue and cannot loop."
                )
                continue
            findings.append(
                {
                    "cue_id": cue.cue_id,
                    "request_id": request.request_id,
                    "asset_id": asset.asset_id,
                    "planned_duration_sec": required_duration,
                    "actual_duration_sec": actual_duration,
                    "loop_required": actual_duration + 0.01 < required_duration,
                    "trim_required": actual_duration > required_duration + 0.01,
                    **inspected,
                }
            )
            updated_assets.append(
                replace(
                    asset,
                    duration_sec=actual_duration,
                    metadata={
                        **asset.metadata,
                        "audio_inspection": inspected,
                        "sound_cue_id": cue.cue_id,
                        "sound_cue_ready": True,
                    },
                )
            )
        report = {
            "kind": "obify.v2.audio_cue_readiness",
            "status": "blocked" if errors else "ready",
            "findings": findings,
            "errors": errors,
        }
        report_path = context.cache.review_artifact("audio-cue-readiness")
        context.manifests.write_json(report_path, report)
        if errors:
            raise AudioCueReadinessError(" ".join(errors))
        by_id = {asset.asset_id: asset for asset in updated_assets}
        merged_assets = tuple(by_id.get(asset.asset_id, asset) for asset in plan.assets)
        return state.with_assets(replace(plan, assets=merged_assets)).with_artifact(
            "audio_cue_readiness",
            {"status": "ready", "path": context.project.relative_path(report_path)},
        )


def _inspect_audio(path: Path, *, ffprobe_exe: str, ffmpeg_exe: str) -> dict[str, object] | None:
    if not path.exists():
        return None
    result = subprocess.run(
        [
            ffprobe_exe,
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,sample_rate,channels",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return None
    try:
        payload = json.loads(result.stdout)
        stream = next(item for item in payload.get("streams", ()) if item.get("codec_type") == "audio")
        duration = float(payload.get("format", {}).get("duration"))
    except (json.JSONDecodeError, StopIteration, TypeError, ValueError):
        return None
    return {
        "duration_sec": round(duration, 3),
        "sample_rate": int(stream["sample_rate"]) if stream.get("sample_rate") else None,
        "channels": int(stream["channels"]) if stream.get("channels") else None,
        "mean_volume_db": _mean_volume(path, ffmpeg_exe=ffmpeg_exe),
    }


def _mean_volume(path: Path, *, ffmpeg_exe: str) -> float | None:
    result = subprocess.run(
        [ffmpeg_exe, "-hide_banner", "-i", str(path), "-af", "volumedetect", "-f", "null", "NUL"],
        capture_output=True,
        text=True,
    )
    for line in (result.stderr or "").splitlines():
        if "mean_volume:" not in line:
            continue
        try:
            return float(line.split("mean_volume:", 1)[1].strip().split(" ", 1)[0])
        except ValueError:
            return None
    return None
