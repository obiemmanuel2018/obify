from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from obify.generation.providers.fal.client import FalClient
from obify.generation.providers.fal.config import FalClientConfig
from obify.generation.providers.fal.errors import FalClientError, FalModelResponseError, FalProviderError
from obify.generation.providers.fal.metadata import safe_response_metadata
from obify.generation.providers.fal.models import image_to_video_arguments
from obify.generation.providers.fal.responses import video_url
from obify.generation.providers.fal.storage import cached_upload


@dataclass(frozen=True)
class FalSdkMotionClient:
    """Fal SDK-backed image-to-video transport used by Obify motion rendering."""

    api_key: str | None = None
    upload_cache: dict[str, str] = field(default_factory=dict, compare=False, repr=False)
    request_timeout_sec: float = 120.0
    poll_interval_sec: float = 2.0
    max_wait_sec: float = 900.0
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
        try:
            image_url = self._upload(image_path)
            arguments = image_to_video_arguments(
                image_url=image_url,
                prompt=prompt,
                negative_prompt=negative_prompt,
            )
            response = self._fal_client().subscribe(model=model, arguments=arguments)
            output_url = video_url(response)
            self._fal_client().download_url(output_url, output_path, timeout_sec=300)
        except (FalClientError, FalModelResponseError, OSError) as exc:
            raise FalProviderError(f"Fal motion generation failed for model {model!r}: {exc}") from exc
        return {
            "model": model,
            "source_image_uploaded": True,
            "requested_duration_sec": duration_sec,
            "response": safe_response_metadata(response),
        }

    def _upload(self, path: Path) -> str:
        try:
            return cached_upload(
                client=self._fal_client(),
                cache=self.upload_cache,
                path=path,
                label="motion source image",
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
