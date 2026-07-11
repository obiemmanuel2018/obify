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
    max_reference_images: int = 4
    reference_mode: str = "list"
    name: str = "fal"

    def output_suffix(self, request: AssetRequest) -> str:
        return ".png"

    def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
        if request.kind != "image":
            raise FalImageProviderError(f"FalImageProvider cannot generate {request.kind!r} assets")
        route = _reference_route(request, max_reference_images=self._effective_max_reference_images())
        references = route.reference_images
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
                "reference_images_available_count": route.available_count,
                "reference_images_dropped_count": route.dropped_count,
                "reference_routing": {
                    "provider": self.name,
                    "max_reference_images": self.max_reference_images,
                    "effective_max_reference_images": self._effective_max_reference_images(),
                    "reference_mode": self.reference_mode,
                    "selected_by_character": route.selected_by_character,
                    "dropped_reference_images": route.dropped_reference_images,
                },
                "reference_set_ids": tuple(request.metadata.get("reference_set_ids", ())),
                "character_ids": tuple(request.metadata.get("character_ids", ())),
                "continuity_lock": request.metadata.get("continuity_lock", "none"),
                "source_request_id": request.request_id,
                "provider_response": response,
            },
        )

    def _effective_max_reference_images(self) -> int:
        if self.reference_mode == "single":
            return 1
        if self.reference_mode != "list":
            raise FalImageProviderError("Fal reference_mode must be list or single")
        return self.max_reference_images


@dataclass(frozen=True)
class ReferenceRoute:
    reference_images: tuple[str, ...]
    selected_by_character: dict[str, tuple[str, ...]]
    dropped_reference_images: tuple[str, ...] = ()

    @property
    def available_count(self) -> int:
        return len(self.reference_images) + len(self.dropped_reference_images)

    @property
    def dropped_count(self) -> int:
        return len(self.dropped_reference_images)


def _reference_route(request: AssetRequest, *, max_reference_images: int) -> ReferenceRoute:
    if max_reference_images < 1:
        raise FalImageProviderError("Fal max_reference_images must be at least 1")
    by_character = _character_reference_images(request)
    if by_character:
        return _select_character_references(
            request,
            by_character,
            max_reference_images=max_reference_images,
        )
    references = _references(request)
    selected = references[:max_reference_images]
    return ReferenceRoute(
        reference_images=selected,
        selected_by_character={},
        dropped_reference_images=references[max_reference_images:],
    )


def _character_reference_images(request: AssetRequest) -> dict[str, tuple[str, ...]]:
    raw = request.metadata.get("character_reference_images", {})
    if raw in ({}, None):
        return {}
    if not isinstance(raw, dict):
        raise FalImageProviderError(f"{request.request_id}: character_reference_images must be a mapping")
    by_character: dict[str, tuple[str, ...]] = {}
    for character_id, value in raw.items():
        if not isinstance(character_id, str) or not character_id.strip():
            raise FalImageProviderError(f"{request.request_id}: character_reference_images keys must be character ids")
        if isinstance(value, str):
            value = (value,)
        if not isinstance(value, (list, tuple)) or not all(isinstance(path, str) and path.strip() for path in value):
            raise FalImageProviderError(
                f"{request.request_id}: character_reference_images.{character_id} must be a list of paths"
            )
        references = tuple(path for path in value if path.strip())
        if references:
            by_character[character_id.strip()] = references
    return by_character


def _select_character_references(
    request: AssetRequest,
    by_character: dict[str, tuple[str, ...]],
    *,
    max_reference_images: int,
) -> ReferenceRoute:
    ordered_ids = _request_character_ids(request)
    ordered_ids = tuple(
        dict.fromkeys(
            (*ordered_ids, *(character_id for character_id in by_character if character_id not in ordered_ids))
        )
    )
    selected: list[str] = []
    selected_by_character: dict[str, list[str]] = {character_id: [] for character_id in ordered_ids}
    dropped: list[str] = []

    for character_id in ordered_ids:
        references = by_character.get(character_id, ())
        if not references:
            continue
        if len(selected) < max_reference_images:
            selected.append(references[0])
            selected_by_character[character_id].append(references[0])
        else:
            dropped.append(references[0])

    for character_id in ordered_ids:
        for reference in by_character.get(character_id, ())[1:]:
            if len(selected) < max_reference_images:
                selected.append(reference)
                selected_by_character[character_id].append(reference)
            else:
                dropped.append(reference)

    selected_by_character_tupled = {
        character_id: tuple(references)
        for character_id, references in selected_by_character.items()
        if references
    }
    return ReferenceRoute(
        reference_images=tuple(selected),
        selected_by_character=selected_by_character_tupled,
        dropped_reference_images=tuple(dropped),
    )


def _request_character_ids(request: AssetRequest) -> tuple[str, ...]:
    raw = request.metadata.get("character_ids") or request.metadata.get("visible_characters") or ()
    if isinstance(raw, str):
        raw = (raw,)
    if not isinstance(raw, (list, tuple)):
        raise FalImageProviderError(f"{request.request_id}: character_ids must be a list of strings")
    return tuple(dict.fromkeys(str(value).strip() for value in raw if str(value).strip()))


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
