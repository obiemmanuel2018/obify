from __future__ import annotations

import importlib
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from obify.core.settings import FalProviderSettings
from obify.generation.errors import NonRetryableProviderError, RetryableProviderError
from obify.generation.models import GenerationJob
from obify.generation.providers.base import ProgressCallback, ProviderResult, emit_progress


@dataclass(frozen=True)
class FalImageProvider:
    settings: FalProviderSettings
    download_timeout_sec: int = 120

    def generate_image(
        self,
        job: GenerationJob,
        *,
        progress_callback: ProgressCallback | None = None,
    ) -> ProviderResult:
        api_key = os.environ.get(self.settings.api_key_env)
        if not api_key:
            raise NonRetryableProviderError(
                f"missing API key env var {self.settings.api_key_env}"
            )
        if not job.prompt or not job.prompt.strip():
            raise NonRetryableProviderError(f"image job {job.scene_id!r} requires prompt")

        model_id = str(job.model or self.settings.image_model)
        fal_client = _fal_client(api_key)
        _emit_provider_progress(
            progress_callback,
            job,
            event="provider_started",
            stage="initializing image request",
            model_id=model_id,
        )

        try:
            reference_urls = _upload_reference_images(
                fal_client,
                job,
                progress_callback=progress_callback,
            )
            arguments = _image_arguments(
                job,
                default_size=self.settings.image_size,
                reference_urls=reference_urls,
                reference_argument=self.settings.image_reference_argument,
                reference_mode=self.settings.image_reference_mode,
            )
            request_model_id = (
                self.settings.image_reference_model
                if reference_urls and self.settings.image_reference_model
                else model_id
            )
            _emit_provider_progress(
                progress_callback,
                job,
                event="provider_request",
                stage="submitting image generation",
                model_id=request_model_id,
                reference_count=len(reference_urls),
            )
            result = fal_client.subscribe(request_model_id, arguments=arguments)
        except Exception as exc:
            raise RetryableProviderError(f"fal image generation failed: {exc}") from exc

        image_url = _first_image_url(result)
        image_bytes = self._download_image(job, image_url, progress_callback=progress_callback)
        if not image_bytes:
            raise RetryableProviderError("fal returned an empty image")

        job.output_path.parent.mkdir(parents=True, exist_ok=True)
        job.output_path.write_bytes(image_bytes)
        _emit_provider_progress(
            progress_callback,
            job,
            event="provider_completed",
            stage="image saved",
            model_id=request_model_id,
        )
        return ProviderResult(
            output_path=str(job.output_path),
            provider_job_id=_request_id(result),
            metadata={
                "model_id": request_model_id,
                "image_url": image_url,
                "character_reference_count": len(reference_urls),
            },
        )

    def generate_video(
        self,
        job: GenerationJob,
        *,
        progress_callback: ProgressCallback | None = None,
    ) -> ProviderResult:
        api_key = os.environ.get(self.settings.api_key_env)
        if not api_key:
            raise NonRetryableProviderError(
                f"missing API key env var {self.settings.api_key_env}"
            )
        if not job.prompt or not job.prompt.strip():
            raise NonRetryableProviderError(f"motion job {job.scene_id!r} requires prompt")
        if job.source_path is None:
            raise NonRetryableProviderError(f"motion job {job.scene_id!r} requires source image")
        if not job.source_path.exists():
            raise NonRetryableProviderError(f"motion source image missing: {job.source_path}")

        model_id = str(job.model or self.settings.motion_model)
        fal_client = _fal_client(api_key)
        _emit_provider_progress(
            progress_callback,
            job,
            event="provider_started",
            stage="initializing motion request",
            model_id=model_id,
        )
        try:
            _emit_provider_progress(
                progress_callback,
                job,
                event="provider_upload",
                stage="uploading source image",
            )
            image_url = fal_client.upload_file(job.source_path)
            _emit_provider_progress(
                progress_callback,
                job,
                event="provider_request",
                stage="submitting motion generation",
                model_id=model_id,
            )
            result = fal_client.subscribe(
                model_id,
                arguments=_motion_arguments(
                    job,
                    image_url=image_url,
                    default_aspect_ratio=self.settings.motion_aspect_ratio,
                    default_cfg_scale=self.settings.motion_cfg_scale,
                ),
            )
        except Exception as exc:
            raise RetryableProviderError(f"fal motion generation failed: {exc}") from exc

        video_url = _video_url(result)
        video_bytes = self._download_file(
            job,
            video_url,
            accept="video/*",
            progress_callback=progress_callback,
        )
        if not video_bytes:
            raise RetryableProviderError("fal returned an empty video")

        job.output_path.parent.mkdir(parents=True, exist_ok=True)
        job.output_path.write_bytes(video_bytes)
        _emit_provider_progress(
            progress_callback,
            job,
            event="provider_completed",
            stage="motion saved",
            model_id=model_id,
        )
        return ProviderResult(
            output_path=str(job.output_path),
            provider_job_id=_request_id(result),
            metadata={
                "model_id": model_id,
                "image_url": image_url,
                "video_url": video_url,
            },
        )

    def _download_image(
        self,
        job: GenerationJob,
        url: str,
        *,
        progress_callback: ProgressCallback | None = None,
    ) -> bytes:
        return self._download_file(
            job,
            url,
            accept="image/*",
            progress_callback=progress_callback,
        )

    def _download_file(
        self,
        job: GenerationJob,
        url: str,
        *,
        accept: str,
        progress_callback: ProgressCallback | None = None,
    ) -> bytes:
        _emit_provider_progress(
            progress_callback,
            job,
            event="provider_download",
            stage="downloading generated media",
            url=url,
        )
        request = Request(url, headers={"Accept": accept}, method="GET")
        try:
            with urlopen(request, timeout=self.download_timeout_sec) as response:
                return response.read()
        except HTTPError as exc:
            if exc.code in {408, 409, 429, 500, 502, 503, 504}:
                raise RetryableProviderError(f"fal media download HTTP {exc.code}") from exc
            raise NonRetryableProviderError(f"fal media download HTTP {exc.code}") from exc
        except URLError as exc:
            raise RetryableProviderError(f"fal media download failed: {exc}") from exc


def _fal_client(api_key: str):
    os.environ["FAL_KEY"] = api_key
    return importlib.import_module("fal_client")


def _image_arguments(
    job: GenerationJob,
    *,
    default_size: str,
    reference_urls: list[str] | None = None,
    reference_argument: str = "image_urls",
    reference_mode: str = "list",
) -> dict[str, Any]:
    prompt = job.prompt.strip() if job.prompt else ""
    if reference_urls:
        prompt = _reference_guided_prompt(prompt)
    arguments: dict[str, Any] = {
        "prompt": prompt,
        "image_size": job.params.get("size") or default_size,
        "num_images": 1,
    }
    if reference_urls:
        if reference_mode == "single":
            arguments[reference_argument] = reference_urls[0]
        else:
            arguments[reference_argument] = reference_urls
    if job.params.get("negative_prompt"):
        arguments["negative_prompt"] = job.params["negative_prompt"]
    if job.params.get("seed") is not None:
        arguments["seed"] = job.params["seed"]
    return arguments


def _reference_guided_prompt(prompt: str) -> str:
    instruction = (
        "Use the provided reference image(s) as the character identity source. "
        "Preserve the same face, age, skin tone, hair, wardrobe, and head covering; "
        "change only the pose, action, lighting, camera angle, and environment requested by the scene."
    )
    return f"{prompt}\n\n{instruction}" if prompt else instruction


def _upload_reference_images(
    fal_client: Any,
    job: GenerationJob,
    *,
    progress_callback: ProgressCallback | None = None,
) -> list[str]:
    references = job.params.get("character_reference_images") or []
    if not references:
        return []
    if not hasattr(fal_client, "upload_file"):
        raise NonRetryableProviderError("fal client cannot upload character reference images")
    urls: list[str] = []
    for raw in references:
        path = Path(str(raw))
        if not path.exists():
            raise NonRetryableProviderError(f"character reference image missing: {path}")
        _emit_provider_progress(
            progress_callback,
            job,
            event="provider_upload",
            stage="uploading character references",
            reference_path=str(path),
        )
        urls.append(str(fal_client.upload_file(path)))
    return urls


def _motion_arguments(
    job: GenerationJob,
    *,
    image_url: str,
    default_aspect_ratio: str,
    default_cfg_scale: float,
) -> dict[str, Any]:
    arguments: dict[str, Any] = {
        "prompt": job.prompt.strip() if job.prompt else "",
        "image_url": image_url,
        "aspect_ratio": job.params.get("aspect_ratio") or default_aspect_ratio,
        "cfg_scale": job.params.get("cfg_scale") or default_cfg_scale,
    }
    duration = job.params.get("duration_sec")
    if duration is not None:
        arguments["duration"] = _kling_duration(duration)
    if job.params.get("negative_prompt"):
        arguments["negative_prompt"] = job.params["negative_prompt"]
    if job.params.get("seed") is not None:
        arguments["seed"] = job.params["seed"]
    return arguments


def _kling_duration(value: object) -> str:
    duration = float(value)
    return "5" if duration <= 7.5 else "10"


def _first_image_url(result: Any) -> str:
    if not isinstance(result, dict):
        raise RetryableProviderError("fal returned an unexpected response")
    images = result.get("images")
    if not isinstance(images, list) or not images:
        raise RetryableProviderError("fal response did not include images")
    first = images[0]
    if not isinstance(first, dict):
        raise RetryableProviderError("fal image response was malformed")
    url = first.get("url")
    if not isinstance(url, str) or not url.strip():
        raise RetryableProviderError("fal image response did not include an image URL")
    return url.strip()


def _video_url(result: Any) -> str:
    if not isinstance(result, dict):
        raise RetryableProviderError("fal returned an unexpected response")
    video = result.get("video")
    if not isinstance(video, dict):
        raise RetryableProviderError("fal response did not include video")
    url = video.get("url")
    if not isinstance(url, str) or not url.strip():
        raise RetryableProviderError("fal video response did not include a video URL")
    return url.strip()


def _request_id(result: Any) -> str | None:
    if not isinstance(result, dict):
        return None
    for key in ("request_id", "requestId", "id"):
        value = result.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _emit_provider_progress(
    progress_callback: ProgressCallback | None,
    job: GenerationJob,
    *,
    event: str,
    stage: str,
    **payload: Any,
) -> None:
    emit_progress(
        progress_callback,
        {
            "event": event,
            "provider": "fal",
            "asset_type": job.asset_type.value,
            "scene_id": job.scene_id,
            "stage": stage,
            **payload,
        },
    )
