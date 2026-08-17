from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from obify.generation.providers.fal.client import FalClient
from obify.generation.providers.fal.config import FalClientConfig
from obify.generation.providers.fal.errors import (
    FalClientError,
    FalModelResponseError,
    FalProviderError,
)
from obify.generation.providers.fal.metadata import safe_response_metadata
from obify.generation.providers.fal.models import image_to_video_arguments
from obify.generation.providers.fal.remote_outputs import (
    read_matching_remote_output_record,
    remote_output_record,
    remote_output_sidecar_path,
    write_remote_output_record,
)
from obify.generation.providers.fal.responses import video_url
from obify.generation.providers.fal.retry import retry_fal_transient
from obify.generation.providers.fal.storage import cached_upload


@dataclass(frozen=True)
class FalSdkMotionClient:
    """Fal SDK-backed image-to-video transport used by Obify motion rendering."""

    api_key: str | None = None
    upload_cache: dict[str, str] = field(default_factory=dict, compare=False, repr=False)
    upload_cache_path: Path | None = field(default=None, compare=False, repr=False)
    request_timeout_sec: float = 120.0
    poll_interval_sec: float = 2.0
    max_wait_sec: float = 900.0
    retry_attempts: int = 3
    retry_backoff_sec: float = 2.0
    sdk_client: object | None = field(default=None, compare=False, repr=False)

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
        self._require_api_key()
        if not image_path.exists():
            raise FalProviderError(f"Fal motion source image does not exist: {image_path}")
        inputs = _video_remote_inputs(
            image_path=image_path,
            prompt=prompt,
            negative_prompt=negative_prompt,
            duration_sec=duration_sec,
        )
        recovered = self._download_recorded_output(
            model=model,
            output_path=output_path,
            inputs=inputs,
            duration_sec=duration_sec,
        )
        if recovered is not None:
            return recovered
        try:
            image_url = self._upload(image_path)
            arguments = image_to_video_arguments(
                image_url=image_url,
                prompt=prompt,
                negative_prompt=negative_prompt,
            )
            fal_client = self._fal_client()
            response = retry_fal_transient(
                lambda: fal_client.subscribe(model=model, arguments=arguments),
                attempts=self.retry_attempts,
                backoff_sec=self.retry_backoff_sec,
                label=f"Fal motion generation {model}",
            )
            output_url = video_url(response)
        except (FalClientError, FalModelResponseError, OSError) as exc:
            raise FalProviderError(
                f"Fal motion generation failed for model {model!r}: {exc}"
            ) from exc
        sidecar_path = remote_output_sidecar_path(output_path, kind="video")
        sidecar = remote_output_record(
            kind="video",
            model=model,
            inputs=inputs,
            output_url=output_url,
            response=response,
        )
        write_remote_output_record(sidecar_path, sidecar)
        try:
            retry_fal_transient(
                lambda: fal_client.download_url(output_url, output_path, timeout_sec=300),
                attempts=self.retry_attempts,
                backoff_sec=self.retry_backoff_sec,
                label=f"Fal motion download {model}",
            )
        except (FalClientError, OSError) as exc:
            raise FalProviderError(
                f"Fal motion generation completed for model {model!r}, "
                "but downloading its output failed. "
                f"Recorded remote output at {sidecar_path}: {exc}"
            ) from exc
        return {
            "model": model,
            "source_image_uploaded": True,
            "requested_duration_sec": duration_sec,
            "output_url": output_url,
            "remote_output_record": sidecar_path.as_posix(),
            "response": safe_response_metadata(response),
        }

    def _download_recorded_output(
        self,
        *,
        model: str,
        output_path: Path,
        inputs: dict[str, Any],
        duration_sec: float | None,
    ) -> dict[str, Any] | None:
        sidecar_path = remote_output_sidecar_path(output_path, kind="video")
        record = read_matching_remote_output_record(
            sidecar_path,
            kind="video",
            model=model,
            inputs=inputs,
        )
        if record is None:
            return None
        output_url = record["output_url"]
        try:
            fal_client = self._fal_client()
            retry_fal_transient(
                lambda: fal_client.download_url(output_url, output_path, timeout_sec=300),
                attempts=self.retry_attempts,
                backoff_sec=self.retry_backoff_sec,
                label=f"Fal recorded motion download {model}",
            )
        except (FalClientError, OSError) as exc:
            raise FalProviderError(
                f"Fal motion generation already completed for model {model!r}, "
                f"but downloading its recorded output failed. Retry later; "
                f"remote output is recorded at {sidecar_path}: {exc}"
            ) from exc
        return {
            "model": model,
            "source_image_uploaded": True,
            "requested_duration_sec": duration_sec,
            "output_url": output_url,
            "remote_output_record": sidecar_path.as_posix(),
            "recovered_from_remote_output": True,
            "response": record.get("response", {}),
        }

    def _upload(self, path: Path) -> str:
        try:
            fal_client = self._fal_client()
            return retry_fal_transient(
                lambda: cached_upload(
                    client=fal_client,
                    cache=self.upload_cache,
                    path=path,
                    label="motion source image",
                    cache_path=self.upload_cache_path,
                ),
                attempts=self.retry_attempts,
                backoff_sec=self.retry_backoff_sec,
                label="Fal motion source upload",
            )
        except FalClientError as exc:
            raise FalProviderError(str(exc)) from exc

    def _fal_client(self) -> FalClient:
        return FalClient(
            FalClientConfig(
                api_key=self.api_key,
                default_timeout_sec=self.request_timeout_sec,
                client_timeout_sec=self.max_wait_sec,
            ),
            sdk_client=self.sdk_client,  # type: ignore[arg-type]
        )

    def _require_api_key(self) -> str:
        if not isinstance(self.api_key, str) or not self.api_key.strip():
            raise FalProviderError("missing Fal API key in settings.yaml")
        return self.api_key.strip()


def _video_remote_inputs(
    *,
    image_path: Path,
    prompt: str,
    negative_prompt: str | None,
    duration_sec: float | None,
) -> dict[str, Any]:
    stat = image_path.stat()
    return {
        "image_path": image_path.as_posix(),
        "image_size_bytes": stat.st_size,
        "image_mtime_ns": stat.st_mtime_ns,
        "prompt": prompt,
        "negative_prompt": negative_prompt,
        "duration_sec": duration_sec,
    }
