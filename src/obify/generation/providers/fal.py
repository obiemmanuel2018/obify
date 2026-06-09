from __future__ import annotations

import importlib
import inspect
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from obify.core.settings import FalProviderSettings
from obify.generation.errors import NonRetryableProviderError, RetryableProviderError
from obify.generation.motion.prompts import motion_prompt
from obify.generation.models import AssetType, GenerationJob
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

        reference_urls = _upload_reference_images(
            fal_client,
            job,
            progress_callback=progress_callback,
        )
        reference_model = _job_reference_model(job, self.settings.image_reference_model)
        try:
            result, request_model_id, used_reference_urls = _request_image_generation(
                fal_client,
                job,
                model_id=model_id,
                default_size=self.settings.image_size,
                reference_urls=reference_urls,
                reference_model=reference_model,
                reference_argument=self.settings.image_reference_argument,
                reference_mode=self.settings.image_reference_mode,
                progress_callback=progress_callback,
            )
        except Exception as exc:
            if reference_urls and _is_content_policy_violation(exc):
                _emit_provider_progress(
                    progress_callback,
                    job,
                    event="provider_retry",
                    stage=(
                        "retrying image generation without character references "
                        "(reference-guided request was content-blocked)"
                    ),
                    model_id=model_id,
                    reference_count=0,
                    fallback_reason="content_policy_violation",
                )
                try:
                    result, request_model_id, used_reference_urls = _request_image_generation(
                        fal_client,
                        job,
                        model_id=model_id,
                        default_size=self.settings.image_size,
                        reference_urls=[],
                        use_text_character_references=True,
                        reference_model=reference_model,
                        reference_argument=self.settings.image_reference_argument,
                        reference_mode=self.settings.image_reference_mode,
                        progress_callback=progress_callback,
                    )
                except Exception as retry_exc:
                    if _is_content_policy_violation(retry_exc):
                        raise _content_policy_error(job) from retry_exc
                    raise RetryableProviderError(
                        f"fal image generation failed after retry without references: {retry_exc}"
                    ) from retry_exc
            elif _is_content_policy_violation(exc):
                raise _content_policy_error(job) from exc
            else:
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
                "character_reference_count": len(used_reference_urls),
            },
        )

    def generate_video(
        self,
        job: GenerationJob,
        *,
        progress_callback: ProgressCallback | None = None,
    ) -> ProviderResult:
        if job.asset_type == AssetType.VIDEO and job.source_path is None:
            return self._generate_text_video(job, progress_callback=progress_callback)

        api_key = os.environ.get(self.settings.api_key_env)
        if not api_key:
            raise NonRetryableProviderError(
                f"missing API key env var {self.settings.api_key_env}"
            )
        if not motion_prompt(job):
            raise NonRetryableProviderError(f"motion job {job.scene_id!r} requires prompt")
        if job.source_path is None:
            raise NonRetryableProviderError(f"{job.asset_type.value} job {job.scene_id!r} requires source image")
        if not job.source_path.exists():
            raise NonRetryableProviderError(f"{job.asset_type.value} source image missing: {job.source_path}")

        asset_label = "video" if job.asset_type == AssetType.VIDEO else "motion"
        model_id = str(job.model or self.settings.motion_model)
        fal_client = _fal_client(api_key)
        _emit_provider_progress(
            progress_callback,
            job,
            event="provider_started",
            stage=f"initializing {asset_label} request",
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
                stage=f"submitting {asset_label} generation",
                model_id=model_id,
            )
            result = _subscribe_with_progress(
                fal_client,
                model_id,
                arguments=_motion_arguments(
                    job,
                    image_url=image_url,
                    default_aspect_ratio=self.settings.motion_aspect_ratio,
                    default_cfg_scale=self.settings.motion_cfg_scale,
                ),
                job=job,
                progress_callback=progress_callback,
            )
        except Exception as exc:
            raise RetryableProviderError(f"fal {asset_label} generation failed: {exc}") from exc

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
            stage=f"{asset_label} saved",
            model_id=model_id,
        )
        return ProviderResult(
            output_path=str(job.output_path),
            provider_job_id=_request_id(result),
            metadata={
                "model_id": model_id,
                "image_url": image_url,
                "video_url": video_url,
                "generation_mode": "image_to_video",
            },
        )

    def _generate_text_video(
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
            raise NonRetryableProviderError(f"video job {job.scene_id!r} requires prompt")

        model_id = str(job.model or self.settings.video_model)
        fal_client = _fal_client(api_key)
        _emit_provider_progress(
            progress_callback,
            job,
            event="provider_started",
            stage="initializing video request",
            model_id=model_id,
        )
        try:
            _emit_provider_progress(
                progress_callback,
                job,
                event="provider_request",
                stage="submitting video generation",
                model_id=model_id,
            )
            result = _subscribe_with_progress(
                fal_client,
                model_id,
                arguments=_text_video_arguments(
                    job,
                    default_aspect_ratio=self.settings.motion_aspect_ratio,
                ),
                job=job,
                progress_callback=progress_callback,
            )
        except Exception as exc:
            raise RetryableProviderError(f"fal video generation failed: {exc}") from exc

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
            stage="video saved",
            model_id=model_id,
        )
        return ProviderResult(
            output_path=str(job.output_path),
            provider_job_id=_request_id(result),
            metadata={
                "model_id": model_id,
                "video_url": video_url,
                "generation_mode": "text_to_video",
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


def _job_reference_model(job: GenerationJob, default: str | None) -> str | None:
    value = job.params.get("reference_model")
    if isinstance(value, str):
        stripped = value.strip()
        if stripped:
            return stripped
    return default


def _subscribe_with_progress(
    fal_client: Any,
    model_id: str,
    *,
    arguments: dict[str, Any],
    job: GenerationJob,
    progress_callback: ProgressCallback | None = None,
) -> Any:
    kwargs = _subscribe_progress_kwargs(
        fal_client.subscribe,
        job,
        progress_callback=progress_callback,
    )
    return fal_client.subscribe(model_id, arguments=arguments, **kwargs)


def _request_image_generation(
    fal_client: Any,
    job: GenerationJob,
    *,
    model_id: str,
    default_size: str,
    reference_urls: list[str],
    reference_model: str | None,
    reference_argument: str,
    reference_mode: str,
    use_text_character_references: bool = False,
    progress_callback: ProgressCallback | None = None,
) -> tuple[Any, str, list[str]]:
    arguments = _image_arguments(
        job,
        default_size=default_size,
        reference_urls=reference_urls,
        use_text_character_references=use_text_character_references,
        reference_argument=reference_argument,
        reference_mode=reference_mode,
    )
    request_model_id = reference_model if reference_urls and reference_model else model_id
    _emit_provider_progress(
        progress_callback,
        job,
        event="provider_request",
        stage="submitting image generation",
        model_id=request_model_id,
        reference_count=len(reference_urls),
    )
    result = _subscribe_with_progress(
        fal_client,
        request_model_id,
        arguments=arguments,
        job=job,
        progress_callback=progress_callback,
    )
    return result, request_model_id, reference_urls


def _is_content_policy_violation(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(
        marker in text
        for marker in (
            "content_policy_violation",
            "content policy violation",
            "content checker",
            "flagged by a content",
        )
    )


def _content_policy_error(job: GenerationJob) -> NonRetryableProviderError:
    return NonRetryableProviderError(
        f"fal image generation for {job.scene_id} {job.asset_type.value} was blocked "
        "by the provider content checker. Revise the generation prompt and rerun this asset."
    )


def _subscribe_progress_kwargs(
    subscribe: Any,
    job: GenerationJob,
    *,
    progress_callback: ProgressCallback | None = None,
) -> dict[str, Any]:
    if progress_callback is None:
        return {}

    def on_enqueue(request_id: str) -> None:
        _emit_provider_progress(
            progress_callback,
            job,
            event="provider_enqueued",
            stage="request queued",
            provider_job_id=request_id,
        )

    def on_queue_update(status: Any) -> None:
        _emit_queue_status(progress_callback, job, status)

    return _supported_subscribe_kwargs(
        subscribe,
        {
            "with_logs": True,
            "on_enqueue": on_enqueue,
            "on_queue_update": on_queue_update,
        }
    )


def _supported_subscribe_kwargs(subscribe: Any, kwargs: dict[str, Any]) -> dict[str, Any]:
    try:
        parameters = inspect.signature(subscribe).parameters
    except Exception:
        return kwargs
    if any(param.kind == inspect.Parameter.VAR_KEYWORD for param in parameters.values()):
        return kwargs
    return {key: value for key, value in kwargs.items() if key in parameters}


def _emit_queue_status(
    progress_callback: ProgressCallback | None,
    job: GenerationJob,
    status: Any,
) -> None:
    status_name = type(status).__name__
    payload: dict[str, Any] = {"status": status_name}
    position = getattr(status, "position", None)
    if isinstance(position, int):
        payload["queue_position"] = position
        stage = f"request queued (position {position})"
    elif status_name == "Completed":
        stage = "generation completed"
    elif status_name == "InProgress":
        stage = _fal_log_stage(status) or "processing request"
    else:
        stage = status_name.replace("_", " ").lower()
    _emit_provider_progress(
        progress_callback,
        job,
        event="provider_queue_update",
        stage=stage,
        **payload,
    )


def _fal_log_stage(status: Any) -> str | None:
    logs = getattr(status, "logs", None)
    if not isinstance(logs, list) or not logs:
        return None
    message = _log_message(logs[-1])
    if not message:
        return None
    return f"processing request: {message}"


def _log_message(log: Any) -> str | None:
    if isinstance(log, dict):
        for key in ("message", "msg", "text"):
            value = log.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return None
    value = getattr(log, "message", None)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _image_arguments(
    job: GenerationJob,
    *,
    default_size: str,
    reference_urls: list[str] | None = None,
    use_text_character_references: bool = False,
    reference_argument: str = "image_urls",
    reference_mode: str = "list",
) -> dict[str, Any]:
    prompt = job.prompt.strip() if job.prompt else ""
    if reference_urls:
        prompt = _reference_guided_prompt(prompt, job)
    elif use_text_character_references:
        prompt = _text_character_guided_prompt(prompt, job)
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


def _text_video_arguments(
    job: GenerationJob,
    *,
    default_aspect_ratio: str,
) -> dict[str, Any]:
    arguments: dict[str, Any] = {
        "prompt": job.prompt.strip() if job.prompt else "",
        "aspect_ratio": job.params.get("aspect_ratio") or default_aspect_ratio,
        "generate_audio": False,
    }
    duration = job.params.get("duration_sec")
    if duration is not None:
        arguments["duration"] = _duration_seconds(duration)
    resolution = job.params.get("resolution") or job.params.get("size")
    if resolution:
        arguments["resolution"] = resolution
    if job.params.get("negative_prompt"):
        arguments["negative_prompt"] = job.params["negative_prompt"]
    if job.params.get("seed") is not None:
        arguments["seed"] = job.params["seed"]
    return arguments


def _reference_guided_prompt(prompt: str, job: GenerationJob) -> str:
    instruction = (
        "Use the provided reference image(s) as the character identity source. "
        "Preserve the same face, age, skin tone, hair, wardrobe, and head covering; "
        "change only the pose, action, lighting, camera angle, and environment requested by the scene."
    )
    labels = _reference_image_labels(job)
    if labels:
        instruction = f"{instruction}\n\nReference image labels:\n" + "\n".join(labels)
    return f"{prompt}\n\n{instruction}" if prompt else instruction


def _reference_image_labels(job: GenerationJob) -> list[str]:
    raw_prompts = job.params.get("character_reference_prompts") or []
    raw_images = job.params.get("character_reference_images") or []
    if not isinstance(raw_prompts, list) or not isinstance(raw_images, list):
        return []
    labels: list[str] = []
    image_index = 1
    for item in raw_prompts:
        if not isinstance(item, dict):
            continue
        name = item.get("name") or item.get("id")
        if not isinstance(name, str) or not name.strip():
            continue
        labels.append(f"{image_index}. {name.strip()}")
        image_index += 1
        if image_index > len(raw_images):
            break
    return labels


def _text_character_guided_prompt(prompt: str, job: GenerationJob) -> str:
    notes = _character_reference_notes(job)
    if not notes:
        return prompt
    instruction = (
        "Character identity notes for this retry because image references were omitted. "
        "These are reference notes, not required subjects: only apply a character's "
        "identity details when that character belongs in the main prompt, and do not "
        "add characters that the main prompt does not ask to show. Preserve applicable "
        "character identities using text only.\n\n"
        + "\n\n".join(notes)
    )
    return f"{prompt}\n\n{instruction}" if prompt else instruction


def _character_reference_notes(job: GenerationJob) -> list[str]:
    raw_prompts = job.params.get("character_reference_prompts") or []
    if not isinstance(raw_prompts, list):
        return []
    notes: list[str] = []
    for item in raw_prompts:
        if not isinstance(item, dict):
            continue
        name = item.get("name") or item.get("id")
        prompt = item.get("prompt")
        if not isinstance(name, str) or not name.strip():
            continue
        description = item.get("description")
        visual_traits = item.get("visual_traits")
        detail_parts: list[str] = [f"Character: {name.strip()}"]
        if isinstance(description, str) and description.strip():
            detail_parts.append(f"Description: {_compact_prompt_text(description)}")
        if isinstance(prompt, str) and prompt.strip():
            detail_parts.append(f"Reference prompt: {_compact_prompt_text(prompt)}")
        if isinstance(visual_traits, dict) and visual_traits:
            detail_parts.append(f"Visual traits: {_traits_prompt_text(visual_traits)}")
        if len(detail_parts) == 1:
            continue
        notes.append("\n".join(detail_parts))
    return notes


def _compact_prompt_text(value: str, *, max_chars: int = 700) -> str:
    compact = " ".join(value.split())
    if len(compact) <= max_chars:
        return compact
    return compact[: max_chars - 1].rstrip() + "."


def _traits_prompt_text(value: dict[str, Any], *, max_chars: int = 900) -> str:
    parts = [
        f"{key}: {_trait_prompt_value(item)}"
        for key, item in value.items()
        if item not in (None, "", [], {})
    ]
    return _compact_prompt_text("; ".join(parts), max_chars=max_chars)


def _trait_prompt_value(value: Any) -> str:
    if isinstance(value, dict):
        return ", ".join(
            f"{key}: {_trait_prompt_value(item)}"
            for key, item in value.items()
            if item not in (None, "", [], {})
        )
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value if item not in (None, "", [], {}))
    return str(value)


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
    prompt = motion_prompt(job)
    arguments: dict[str, Any] = {
        "prompt": prompt,
        "image_url": image_url,
        "aspect_ratio": job.params.get("aspect_ratio") or default_aspect_ratio,
        "cfg_scale": job.params.get("cfg_scale") or default_cfg_scale,
        "generate_audio": False,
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


def _duration_seconds(value: object) -> int:
    return max(1, int(round(float(value))))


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
