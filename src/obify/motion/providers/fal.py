from __future__ import annotations

from dataclasses import dataclass, field
import importlib
import json
import os
import time
from pathlib import Path
from typing import Any, Protocol
from urllib.request import urlopen

from obify.domain.motion import MotionProviderRequest, MotionProviderResult
from obify.motion.duration import FFmpegMotionDurationAdapter, MotionDurationAdapter, split_target_duration
from obify.motion.providers.base import MotionProviderError
from obify.motion.registry import FAL_MOTION_CAPABILITIES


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
class FalSdkMotionClient:
    """Concrete Fal SDK transport for image-to-video requests."""

    api_key: str | None = None
    upload_cache: dict[str, str] = field(default_factory=dict, compare=False, repr=False)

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
        api_key = self.api_key
        if not api_key:
            raise FalMotionProviderError("missing Fal API key in settings.yaml")
        if not image_path.exists():
            raise FalMotionProviderError(f"Fal motion source image does not exist: {image_path}")
        try:
            fal_client = importlib.import_module("fal_client")
        except ImportError as exc:
            raise FalMotionProviderError(
                "Fal SDK is not installed; install the provider extra before running live motion generation"
            ) from exc

        previous = _set_fal_key(api_key)
        try:
            image_url = self._upload(fal_client, image_path)
            arguments: dict[str, Any] = {"image_url": image_url, "prompt": prompt}
            if negative_prompt:
                arguments["negative_prompt"] = negative_prompt
            response = fal_client.subscribe(model, arguments=arguments, with_logs=False)
        except Exception as exc:  # provider exception types are owned by the optional SDK
            raise FalMotionProviderError(f"Fal motion generation failed for model {model!r}: {exc}") from exc
        finally:
            _restore_fal_key(previous)

        video_url = _video_url(response)
        _download_video(video_url, output_path)
        return {
            "model": model,
            "source_image_uploaded": True,
            "requested_duration_sec": duration_sec,
            "response": _safe_response_metadata(response),
        }

    @staticmethod
    def _upload_cache_key(path: Path) -> str:
        try:
            stat = path.stat()
        except OSError:
            return path.as_posix()
        return f"{path.as_posix()}:{stat.st_mtime_ns}:{stat.st_size}"

    def _upload(self, fal_client: Any, path: Path) -> str:
        cache_key = self._upload_cache_key(path)
        cached = self.upload_cache.get(cache_key)
        if cached:
            return cached
        last_error: Exception | None = None
        for attempt in range(1, 4):
            try:
                uploaded = str(fal_client.upload_file(path.as_posix(), repository="fal", fallback_repository=[]))
                self.upload_cache[cache_key] = uploaded
                return uploaded
            except TypeError:
                try:
                    uploaded = str(fal_client.upload_file(path.as_posix()))
                    self.upload_cache[cache_key] = uploaded
                    return uploaded
                except Exception as exc:
                    last_error = exc
            except Exception as exc:
                last_error = exc
                if attempt < 3:
                    time.sleep(min(10, attempt * 2))
        raise FalMotionProviderError(f"could not upload Fal motion source image {path}: {last_error}") from last_error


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
            metadata = self.client.render_image_to_video(
                model=model,
                prompt=prompt,
                image_path=source_path,
                output_path=raw_segment_path,
                negative_prompt=_optional_param(request, "negative_prompt"),
                duration_sec=segment_duration,
            )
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


def _video_url(response: object) -> str:
    if not isinstance(response, dict):
        raise FalMotionProviderError("Fal returned an invalid motion response")
    for key in ("video", "output", "file"):
        value = response.get(key)
        if isinstance(value, dict) and isinstance(value.get("url"), str):
            return value["url"]
        if isinstance(value, str) and value.startswith(("http://", "https://")):
            return value
    videos = response.get("videos")
    if isinstance(videos, list) and videos and isinstance(videos[0], dict) and isinstance(videos[0].get("url"), str):
        return videos[0]["url"]
    raise FalMotionProviderError("Fal response did not contain a video URL")


def _download_video(url: str, output_path: Path, *, attempts: int = 3) -> None:
    last_error: OSError | None = None
    for attempt in range(1, attempts + 1):
        try:
            with urlopen(url, timeout=300) as response_stream:  # noqa: S310 - Fal returns the provider result URL.
                output_path.write_bytes(response_stream.read())
            return
        except OSError as exc:
            last_error = exc
            if attempt < attempts:
                time.sleep(min(10, attempt * 2))
    raise FalMotionProviderError(f"could not download Fal motion output after {attempts} attempt(s): {last_error}")


def _safe_params(params: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in params.items() if key not in {"api_key", "key", "token"}}


def _safe_response_metadata(response: object) -> object:
    if not isinstance(response, dict):
        return {"type": type(response).__name__}
    return {key: value for key, value in response.items() if key not in {"api_key", "key", "token"}}


def _set_fal_key(api_key: str) -> str | None:
    previous = os.environ.get("FAL_KEY")
    os.environ["FAL_KEY"] = api_key
    return previous


def _restore_fal_key(previous: str | None) -> None:
    if previous is None:
        os.environ.pop("FAL_KEY", None)
    else:
        os.environ["FAL_KEY"] = previous
