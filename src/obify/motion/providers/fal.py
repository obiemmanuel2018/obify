from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any, Protocol

from obify.domain.motion import MotionProviderRequest, MotionProviderResult
from obify.generation.providers.fal import FalProviderError, FalSdkMotionClient
from obify.motion.duration import FFmpegMotionDurationAdapter, MotionDurationAdapter, split_target_duration
from obify.motion.providers.base import MotionProviderError
from obify.motion.registry import FAL_MOTION_CAPABILITIES

__all__ = [
    "FalMotionClient",
    "FalMotionProvider",
    "FalMotionProviderError",
    "FalSdkMotionClient",
]



class FalMotionProviderError(MotionProviderError):
    """Raised when Fal image-to-video motion rendering fails."""


class FalMotionClient(Protocol):
    """Transport boundary for Fal image-to-video rendering."""

    def render_image_to_video(
        self,
        *,
        model: str,
        prompt: str,
        image_path: Path,
        output_path: Path,
        negative_prompt: str | None = None,
        duration_sec: float | None = None,
    ) -> dict[str, Any]:
        """Write the rendered motion video and return safe provider metadata."""


@dataclass(frozen=True)
class FalMotionProvider:
    """Render MotionProviderRequest objects through Fal image-to-video."""

    client: FalMotionClient
    root: Path | None = None
    duration_adapter: MotionDurationAdapter | None = field(default_factory=FFmpegMotionDurationAdapter)
    capabilities = FAL_MOTION_CAPABILITIES

    def render(self, request: MotionProviderRequest) -> MotionProviderResult:
        if request.provider != "fal":
            raise FalMotionProviderError(f"FalMotionProvider cannot render provider {request.provider!r}")
        model = _required_param(request, "model")
        prompt = _required_param(request, "prompt")
        source_path = _resolve(self.root, request.source_path)
        output_path = _resolve(self.root, request.output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        target_duration = _target_duration(request)
        segment_durations = split_target_duration(target_duration, self.capabilities)
        segment_reports: list[dict[str, Any]] = []
        fitted_segments: list[Path] = []
        for index, segment_duration in enumerate(segment_durations, start=1):
            raw_segment_path = _raw_segment_path(output_path, index=index, count=len(segment_durations))
            fitted_segment_path = output_path if len(segment_durations) == 1 else _fitted_segment_path(output_path, index=index)
            try:
                metadata = self.client.render_image_to_video(
                    model=model,
                    prompt=prompt,
                    image_path=source_path,
                    output_path=raw_segment_path,
                    negative_prompt=_optional_param(request, "negative_prompt"),
                    duration_sec=segment_duration,
                )
            except FalProviderError as exc:
                raise FalMotionProviderError(str(exc)) from exc
            if metadata.get("error"):
                raise FalMotionProviderError(str(metadata["error"]))
            fit = (
                self.duration_adapter.fit_to_duration(
                    raw_segment_path,
                    fitted_segment_path,
                    target_duration_sec=segment_duration,
                )
                if self.duration_adapter is not None
                else None
            )
            if fit is None and raw_segment_path != fitted_segment_path:
                raw_segment_path.replace(fitted_segment_path)
            fitted_segments.append(fitted_segment_path)
            segment_reports.append(
                {
                    "index": index,
                    "target_duration_sec": segment_duration,
                    "raw_output_path": raw_segment_path.as_posix(),
                    "fitted_output_path": fitted_segment_path.as_posix(),
                    "provider_metadata": metadata,
                    "duration_fit": fit.metadata if fit is not None else {"operation": "not_applied"},
                }
            )
        if len(fitted_segments) > 1:
            if self.duration_adapter is None:
                raise FalMotionProviderError("duration adapter is required to concatenate split Fal motion segments")
            concat_fit = self.duration_adapter.concat_segments(
                tuple(fitted_segments),
                output_path,
                target_duration_sec=target_duration,
            )
            segment_reports.append(
                {
                    "index": "concat",
                    "target_duration_sec": target_duration,
                    "fitted_output_path": output_path.as_posix(),
                    "duration_fit": concat_fit.metadata,
                }
            )
        if not output_path.exists() or output_path.stat().st_size <= 0:
            raise FalMotionProviderError(f"Fal motion client did not write output video: {output_path}")
        report_path = _provider_report_path(self.root, request)
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report = {
            "kind": "obify.v2.motion_provider_report",
            "provider": "fal",
            "request_id": request.request_id,
            "clip_id": request.clip_id,
            "source_path": source_path.as_posix(),
            "output_path": output_path.as_posix(),
            "duration_sec": target_duration,
            "segment_durations": segment_durations,
            "params": _safe_params(request.params),
            "segments": segment_reports,
        }
        report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return MotionProviderResult(
            request_id=request.request_id,
            clip_id=request.clip_id,
            provider="fal",
            output_path=output_path.as_posix(),
            status="rendered",
            duration_sec=target_duration,
            report_path=report_path.as_posix(),
            metadata={
                "model": model,
                "provider_report": report_path.as_posix(),
                "segment_count": len(segment_durations),
                "duration_adapter": type(self.duration_adapter).__name__ if self.duration_adapter is not None else None,
            },
        )


def _required_param(request: MotionProviderRequest, key: str) -> str:
    value = request.params.get(key)
    if not isinstance(value, str) or not value.strip():
        raise FalMotionProviderError(f"{request.request_id}: params.{key} is required for Fal motion rendering")
    return value.strip()


def _optional_param(request: MotionProviderRequest, key: str) -> str | None:
    value = request.params.get(key)
    return value.strip() if isinstance(value, str) and value.strip() else None


def _target_duration(request: MotionProviderRequest) -> float:
    try:
        duration = float(request.duration_sec)
    except (TypeError, ValueError) as exc:
        raise FalMotionProviderError(f"{request.request_id}: duration_sec is required for Fal motion rendering") from exc
    if duration <= 0:
        raise FalMotionProviderError(f"{request.request_id}: duration_sec must be greater than zero")
    return round(duration, 3)


def _resolve(root: Path | None, path: str) -> Path:
    candidate = Path(path)
    if candidate.is_absolute() or root is None:
        return candidate
    return root / candidate


def _provider_report_path(root: Path | None, request: MotionProviderRequest) -> Path:
    output = _resolve(root, request.output_path)
    try:
        motion_dir = output.parent.parent
    except IndexError:
        motion_dir = output.parent
    return motion_dir / "provider" / f"{request.clip_id}.fal.json"


def _raw_segment_path(output_path: Path, *, index: int, count: int) -> Path:
    if count == 1:
        return output_path.with_suffix(output_path.suffix + ".provider-raw.mp4")
    return output_path.with_suffix(output_path.suffix + f".segment-{index:03d}.provider-raw.mp4")


def _fitted_segment_path(output_path: Path, *, index: int) -> Path:
    return output_path.with_suffix(output_path.suffix + f".segment-{index:03d}.fit.mp4")


def _safe_params(params: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in params.items() if key not in {"api_key", "key", "token"}}
