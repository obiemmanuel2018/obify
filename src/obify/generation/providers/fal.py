"""Fal image-provider boundary with explicit character-reference routing."""

from __future__ import annotations

from dataclasses import dataclass, field
import importlib
import os
import time
from pathlib import Path
from typing import Any, Protocol
from urllib.request import urlopen

from obify.domain import AssetRef, AssetRequest


class FalImageProviderError(RuntimeError):
    """Raised when Fal image generation cannot honour the requested policy."""


class FalImageClient(Protocol):
    """Transport boundary; the live client is intentionally separate from planning."""

    def generate_image(
        self,
        *,
        model: str,
        prompt: str,
        output_path: Path,
        reference_images: tuple[str, ...],
    ) -> dict[str, Any]:
        """Write the generated file and return provider-specific safe metadata."""


@dataclass(frozen=True)
class FalSdkImageClient:
    """Concrete Fal SDK transport kept below the renderer-agnostic provider."""

    api_key: str | None = None
    reference_argument: str = "image_urls"
    reference_mode: str = "list"
    upload_cache: dict[str, str] = field(default_factory=dict, compare=False, repr=False)

    def check_reference_upload(self, reference_image: str) -> str:
        """Upload one reference image and return its provider URL for readiness checks."""
        api_key = self.api_key
        if not api_key:
            raise FalImageProviderError("missing Fal API key in settings.yaml")
        try:
            fal_client = importlib.import_module("fal_client")
        except ImportError as exc:
            raise FalImageProviderError(
                "Fal SDK is not installed; install the provider extra before running live image generation"
            ) from exc
        previous = _set_fal_key(api_key)
        try:
            return self._upload(fal_client, reference_image)
        finally:
            _restore_fal_key(previous)

    def generate_image(
        self,
        *,
        model: str,
        prompt: str,
        output_path: Path,
        reference_images: tuple[str, ...],
    ) -> dict[str, Any]:
        api_key = self.api_key
        if not api_key:
            raise FalImageProviderError("missing Fal API key in settings.yaml")
        try:
            fal_client = importlib.import_module("fal_client")
        except ImportError as exc:
            raise FalImageProviderError(
                "Fal SDK is not installed; install the provider extra before running live image generation"
            ) from exc
        arguments: dict[str, Any] = {"prompt": prompt}
        previous = _set_fal_key(api_key)
        try:
            if reference_images:
                uploaded = tuple(self._upload(fal_client, path) for path in reference_images)
                arguments[self.reference_argument] = uploaded[0] if self.reference_mode == "single" else list(uploaded)
            response = fal_client.subscribe(model, arguments=arguments, with_logs=False)
        except Exception as exc:  # provider exception types are owned by the optional SDK
            raise FalImageProviderError(f"Fal generation failed for model {model!r}: {exc}") from exc
        finally:
            _restore_fal_key(previous)
        url = _image_url(response)
        _download_image(url, output_path)
        return {"model": model, "reference_count": len(reference_images)}

    @staticmethod
    def _upload_cache_key(path: str) -> str:
        item = Path(path)
        try:
            stat = item.stat()
        except OSError:
            return item.as_posix()
        return f"{item.as_posix()}:{stat.st_mtime_ns}:{stat.st_size}"

    def _upload(self, fal_client: Any, path: str) -> str:
        cache_key = self._upload_cache_key(path)
        cached = self.upload_cache.get(cache_key)
        if cached:
            return cached
        last_error: Exception | None = None
        for attempt in range(1, 4):
            try:
                uploaded = str(fal_client.upload_file(path, repository="fal", fallback_repository=[]))
                self.upload_cache[cache_key] = uploaded
                return uploaded
            except TypeError:
                try:
                    uploaded = str(fal_client.upload_file(path))
                    self.upload_cache[cache_key] = uploaded
                    return uploaded
                except Exception as exc:
                    last_error = exc
            except Exception as exc:
                last_error = exc
                if attempt < 3:
                    time.sleep(min(10, attempt * 2))
        raise FalImageProviderError(f"could not upload Fal reference image {path}: {last_error}") from last_error


@dataclass(frozen=True)
class FalImageProvider:
    """Route normal and continuity-bound requests to the correct Fal model."""

    client: FalImageClient
    model: str
    reference_model: str | None = None
    name: str = "fal"

    def output_suffix(self, request: AssetRequest) -> str:
        return ".png"

    def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
        if request.kind != "image":
            raise FalImageProviderError(f"FalImageProvider cannot generate {request.kind!r} assets")
        references = _references(request)
        model = self.reference_model if references else self.model
        if references and not model:
            raise FalImageProviderError(
                f"{request.request_id}: references are bound but no Fal reference_model is configured"
            )
        if not model:
            raise FalImageProviderError("Fal image model is required")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        response = self.client.generate_image(
            model=model,
            prompt=request.prompt or "",
            output_path=output_path,
            reference_images=references,
        )
        if not output_path.exists():
            raise FalImageProviderError(f"{request.request_id}: Fal client did not write {output_path}")
        return AssetRef(
            asset_id=request.request_id,
            kind="image",
            path=output_path.as_posix(),
            scene_id=request.scene_id,
            beat_id=request.beat_id,
            duration_sec=request.duration_sec,
            metadata={
                "provider": self.name,
                "model": model,
                "reference_model_used": bool(references),
                "reference_image_count": len(references),
                "reference_set_ids": tuple(request.metadata.get("reference_set_ids", ())),
                "character_ids": tuple(request.metadata.get("character_ids", ())),
                "continuity_lock": request.metadata.get("continuity_lock", "none"),
                "source_request_id": request.request_id,
                "provider_response": response,
            },
        )


def _references(request: AssetRequest) -> tuple[str, ...]:
    raw = request.metadata.get("reference_images", ())
    if not isinstance(raw, (list, tuple)) or not all(isinstance(path, str) and path.strip() for path in raw):
        raise FalImageProviderError(f"{request.request_id}: reference_images must be a list of paths")
    return tuple(path for path in raw if path.strip())


def _image_url(response: object) -> str:
    if not isinstance(response, dict):
        raise FalImageProviderError("Fal returned an invalid image response")
    images = response.get("images")
    if isinstance(images, list) and images and isinstance(images[0], dict) and isinstance(images[0].get("url"), str):
        return images[0]["url"]
    image = response.get("image")
    if isinstance(image, dict) and isinstance(image.get("url"), str):
        return image["url"]
    raise FalImageProviderError("Fal response did not contain an image URL")


def _download_image(url: str, output_path: Path, *, attempts: int = 3) -> None:
    last_error: OSError | None = None
    for attempt in range(1, attempts + 1):
        try:
            with urlopen(url, timeout=120) as response_stream:  # noqa: S310 - Fal returns the provider result URL.
                output_path.write_bytes(response_stream.read())
            return
        except OSError as exc:
            last_error = exc
            if attempt < attempts:
                time.sleep(min(10, attempt * 2))
    raise FalImageProviderError(f"could not download Fal image output after {attempts} attempt(s): {last_error}")


def _set_fal_key(api_key: str) -> str | None:
    previous = os.environ.get("FAL_KEY")
    os.environ["FAL_KEY"] = api_key
    return previous


def _restore_fal_key(previous: str | None) -> None:
    if previous is None:
        os.environ.pop("FAL_KEY", None)
    else:
        os.environ["FAL_KEY"] = previous
