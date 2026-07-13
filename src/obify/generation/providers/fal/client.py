from __future__ import annotations

import importlib
import mimetypes
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol
from urllib.request import urlopen

from obify.generation.providers.fal.config import FalClientConfig
from obify.generation.providers.fal.errors import FalClientError, FalUploadError


class FalSyncClientProtocol(Protocol):
    def upload_file(self, path: str) -> str:
        """Upload a local file to Fal CDN and return a public URL."""

    def subscribe(
        self,
        application: str,
        arguments: dict[str, Any],
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Run a queued Fal model request and return its result."""


class FalModuleClient:
    """Adapter over the official `fal_client` Python package."""

    def __init__(self, *, api_key: str, default_timeout_sec: float) -> None:
        module = importlib.import_module("fal_client")
        sync_client = getattr(module, "SyncClient", None)
        if sync_client is not None:
            self._client = sync_client(key=api_key, default_timeout=default_timeout_sec)
            self._module = None
        else:
            # Older fal-client releases expose module-level functions only. Use
            # explicit credentials without leaking the key into Obify metadata.
            config = getattr(module, "config", None)
            if callable(config):
                config(credentials=api_key)
            else:
                raise FalClientError("fal-client does not expose SyncClient or config(credentials=...)")
            self._client = None
            self._module = module

    def upload_file(self, path: str) -> str:
        if self._client is not None:
            return self._client.upload_file(path)
        return self._module.upload_file(path)

    def subscribe(self, application: str, arguments: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        if self._client is not None:
            return self._client.subscribe(application, arguments, **kwargs)
        return self._module.subscribe(application, arguments=arguments, **kwargs)


@dataclass(frozen=True)
class FalClient:
    """Small Obify boundary around Fal's official Python SDK."""

    config: FalClientConfig
    sdk_client: FalSyncClientProtocol | None = field(default=None, compare=False, repr=False)

    def upload_file(self, path: Path) -> str:
        if not path.exists():
            raise FalUploadError(f"Fal upload source does not exist: {path}")
        try:
            uploaded = self._client().upload_file(path.as_posix())
        except Exception as exc:
            raise FalUploadError(f"could not upload Fal file {path}: {exc}") from exc
        if not isinstance(uploaded, str) or not uploaded.strip():
            raise FalUploadError(f"Fal upload did not return a URL for {path}")
        return uploaded

    def subscribe(self, *, model: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(model, str) or not model.strip():
            raise FalClientError("Fal model is required")
        try:
            response = self._client().subscribe(
                model.strip("/"),
                arguments,
                with_logs=self.config.with_logs,
                headers=dict(self.config.headers),
                start_timeout=self.config.start_timeout_sec,
                client_timeout=self.config.client_timeout_sec,
            )
        except Exception as exc:
            raise FalClientError(f"Fal generation failed for model {model!r}: {exc}") from exc
        if not isinstance(response, dict):
            raise FalClientError(f"Fal response for model {model!r} was not a JSON object")
        return response

    def download_url(self, url: str, output_path: Path, *, timeout_sec: float) -> None:
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            raise FalClientError("Fal output URL was invalid")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with urlopen(url, timeout=timeout_sec) as response_stream:  # noqa: S310 - Fal returns public CDN URLs.
                output_path.write_bytes(response_stream.read())
        except OSError as exc:
            raise FalClientError(f"could not download Fal output {url}: {exc}") from exc

    def _client(self) -> FalSyncClientProtocol:
        if self.sdk_client is not None:
            return self.sdk_client
        api_key = self.config.require_api_key()
        return FalModuleClient(api_key=api_key, default_timeout_sec=self.config.default_timeout_sec)


def guess_content_type(path: Path) -> str:
    mime_type, _encoding = mimetypes.guess_type(path)
    return mime_type or "application/octet-stream"
