"""Fal image-provider boundary with explicit character-reference routing."""

from __future__ import annotations

from dataclasses import dataclass, field
import inspect
from pathlib import Path
from typing import Any, Protocol

from obify.domain import AssetRef, AssetRequest
from obify.generation.providers.fal.client import FalClient
from obify.generation.providers.fal.config import FalClientConfig
from obify.generation.providers.fal.errors import (
    FalClientError,
    FalImageProviderError,
    FalModelResponseError,
)
from obify.generation.providers.fal.metadata import safe_response_metadata
from obify.generation.providers.fal.models import image_arguments
from obify.generation.providers.fal.remote_outputs import (
    read_matching_remote_output_record,
    remote_output_record,
    remote_output_sidecar_path,
    write_remote_output_record,
)
from obify.generation.providers.fal.responses import image_url
from obify.generation.providers.fal.retry import retry_fal_transient
from obify.generation.providers.fal.storage import cached_upload

from .image_compiler import CompiledFalImageRequest, compile_fal_image_request, normalized_references
from .image_profiles import resolve_image_profile


class FalImageClient(Protocol):
    """Transport boundary; the live client is intentionally separate from planning."""

    def generate_image(
        self,
        *,
        model: str,
        prompt: str,
        output_path: Path,
        reference_images: tuple[str, ...],
        generation_arguments: dict[str, Any] | None = None,
        cache_metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Write the generated file and return provider-specific safe metadata."""


@dataclass(frozen=True)
class FalSdkImageClient:
    """Concrete Fal SDK transport kept below the renderer-agnostic provider."""

    api_key: str | None = None
    reference_argument: str = "image_urls"
    reference_mode: str = "list"
    generation_arguments: dict[str, Any] | None = None
    upload_cache: dict[str, str] = field(default_factory=dict, compare=False, repr=False)
    upload_cache_path: Path | None = field(default=None, compare=False, repr=False)
    request_timeout_sec: float = 120.0
    poll_interval_sec: float = 2.0
    max_wait_sec: float = 900.0
    retry_attempts: int = 3
    retry_backoff_sec: float = 2.0
    sdk_client: object | None = field(default=None, compare=False, repr=False)

    def check_reference_upload(self, reference_image: str) -> str:
        """Upload one reference image and return its provider URL for readiness checks."""
        self._require_api_key()
        return self._upload(Path(reference_image))

    def generate_image(
        self,
        *,
        model: str,
        prompt: str,
        output_path: Path,
        reference_images: tuple[str, ...],
        generation_arguments: dict[str, Any] | None = None,
        cache_metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self._require_api_key()
        effective_arguments = (
            generation_arguments if generation_arguments is not None else self.generation_arguments
        )
        recovered = self._download_recorded_output(
            model=model,
            prompt=prompt,
            output_path=output_path,
            reference_images=reference_images,
            generation_arguments=effective_arguments,
            cache_metadata=cache_metadata,
        )
        if recovered is not None:
            return recovered
        try:
            uploaded = tuple(self._upload(Path(path)) for path in reference_images)
            arguments = image_arguments(
                prompt=prompt,
                reference_urls=uploaded,
                reference_argument=self.reference_argument,
                reference_mode=self.reference_mode,
                generation_arguments=effective_arguments,
            )
            fal_client = self._fal_client()
            response = retry_fal_transient(
                lambda: fal_client.subscribe(model=model, arguments=arguments),
                attempts=self.retry_attempts,
                backoff_sec=self.retry_backoff_sec,
                label=f"Fal image generation {model}",
            )
            url = image_url(response)
        except (FalClientError, FalModelResponseError, OSError) as exc:
            raise FalImageProviderError(
                f"Fal generation failed for model {model!r}: {exc}"
            ) from exc
        sidecar_path = remote_output_sidecar_path(output_path, kind="image")
        sidecar = remote_output_record(
            kind="image",
            model=model,
            inputs=_image_remote_inputs(
                prompt=prompt,
                reference_images=reference_images,
                generation_arguments=effective_arguments,
                cache_metadata=cache_metadata,
            ),
            output_url=url,
            response=response,
        )
        write_remote_output_record(sidecar_path, sidecar)
        try:
            retry_fal_transient(
                lambda: fal_client.download_url(
                    url, output_path, timeout_sec=self.request_timeout_sec
                ),
                attempts=self.retry_attempts,
                backoff_sec=self.retry_backoff_sec,
                label=f"Fal image download {model}",
            )
        except (FalClientError, OSError) as exc:
            raise FalImageProviderError(
                f"Fal generation completed for model {model!r}, but downloading its output failed. "
                f"Recorded remote output at {sidecar_path}: {exc}"
            ) from exc
        return {
            "model": model,
            "reference_count": len(reference_images),
            "output_url": url,
            "remote_output_record": sidecar_path.as_posix(),
            "response": safe_response_metadata(response),
        }

    def _download_recorded_output(
        self,
        *,
        model: str,
        prompt: str,
        output_path: Path,
        reference_images: tuple[str, ...],
        generation_arguments: dict[str, Any] | None,
        cache_metadata: dict[str, Any] | None,
    ) -> dict[str, Any] | None:
        sidecar_path = remote_output_sidecar_path(output_path, kind="image")
        record = read_matching_remote_output_record(
            sidecar_path,
            kind="image",
            model=model,
            inputs=_image_remote_inputs(
                prompt=prompt,
                reference_images=reference_images,
                generation_arguments=generation_arguments,
                cache_metadata=cache_metadata,
            ),
        )
        if record is None:
            return None
        url = record["output_url"]
        try:
            fal_client = self._fal_client()
            retry_fal_transient(
                lambda: fal_client.download_url(
                    url, output_path, timeout_sec=self.request_timeout_sec
                ),
                attempts=self.retry_attempts,
                backoff_sec=self.retry_backoff_sec,
                label=f"Fal recorded image download {model}",
            )
        except (FalClientError, OSError) as exc:
            raise FalImageProviderError(
                f"Fal generation already completed for model {model!r}, "
                "but downloading its recorded output failed. "
                f"Retry later; remote output is recorded at {sidecar_path}: {exc}"
            ) from exc
        return {
            "model": model,
            "reference_count": len(reference_images),
            "output_url": url,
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
                    label="reference image",
                    cache_path=self.upload_cache_path,
                ),
                attempts=self.retry_attempts,
                backoff_sec=self.retry_backoff_sec,
                label="Fal reference image upload",
            )
        except FalClientError as exc:
            raise FalImageProviderError(str(exc)) from exc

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
            raise FalImageProviderError("missing Fal API key in settings.yaml")
        return self.api_key.strip()


@dataclass(frozen=True)
class FalImageProvider:
    """Route normal and character-reference requests to the correct Fal model."""

    client: FalImageClient
    model: str
    reference_model: str | None = None
    reference_argument: str = "image_urls"
    max_reference_images: int | None = None
    reference_mode: str = "list"
    model_profile: str = "auto"
    generation_arguments: dict[str, Any] | None = None
    name: str = "fal"

    def output_suffix(self, request: AssetRequest) -> str:
        return ".png"

    def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
        if request.kind != "image":
            raise FalImageProviderError(f"FalImageProvider cannot generate {request.kind!r} assets")
        compiled = self._compile(request)
        references = compiled.reference_images
        required_references = _required_references(request)
        missing_required = tuple(
            path for path in required_references if path not in references
        )
        if missing_required and compiled.profile.name != "generic_fal":
            raise FalImageProviderError(
                f"{request.request_id}: provider routing dropped required character reference(s): "
                + ", ".join(missing_required)
            )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        response = _client_generate_image(
            self.client,
            model=compiled.model,
            prompt=compiled.prompt,
            output_path=output_path,
            reference_images=references,
            generation_arguments=compiled.generation_arguments,
            cache_metadata={
                "image_model_profile": compiled.profile.name,
                "image_model_profile_version": compiled.profile.version,
                "image_generation_fingerprint": compiled.fingerprint,
                "selected_references": compiled.metadata["selected_references"],
            },
        )
        if not output_path.exists():
            raise FalImageProviderError(f"{request.request_id}: Fal client did not write {output_path}")
        previous_frame_path = request.metadata.get("previous_frame_path")
        previous_frame_dropped = isinstance(previous_frame_path, str) and any(
            reference.path == previous_frame_path for reference in compiled.dropped_references
        )
        return AssetRef(
            asset_id=request.request_id,
            kind="image",
            path=output_path.as_posix(),
            scene_id=request.scene_id,
            beat_id=request.beat_id,
            duration_sec=request.duration_sec,
            metadata={
                "provider": self.name,
                "model": compiled.model,
                "reference_model_used": bool(references),
                "reference_image_count": len(references),
                "reference_images_available_count": len(compiled.references) + len(compiled.dropped_references),
                "reference_images_dropped_count": len(compiled.dropped_references),
                "previous_frame_dropped_for_capacity": previous_frame_dropped,
                **(
                    {"continuity_diagnostic": "previous_frame_dropped_for_provider_capacity"}
                    if previous_frame_dropped
                    else {}
                ),
                "reference_routing": {
                    "provider": self.name,
                    "max_reference_images": self.max_reference_images,
                    "effective_max_reference_images": self._effective_max_reference_images(),
                    "reference_mode": self.reference_mode,
                    "selected_by_character": _selected_by_character(compiled),
                    "dropped_reference_images": tuple(
                        reference.path for reference in compiled.dropped_references
                    ),
                },
                "character_ids": request.character_ids,
                "source_request_id": request.request_id,
                "reference_purpose": request.purpose,
                "generation_arguments": compiled.generation_arguments,
                **compiled.metadata,
                "provider_response": response,
            },
        )

    def generation_fingerprint(self, request: AssetRequest) -> str:
        """Stable effective request identity used before an existing output is reused."""
        return self._compile(request).fingerprint

    def effective_reference_capacity(self) -> int | None:
        profile = resolve_image_profile(
            model=self.model,
            reference_model=self.reference_model,
            requested=self.model_profile,
        )
        limits = tuple(
            value
            for value in (profile.max_reference_images, self._effective_max_reference_images())
            if value is not None
        )
        return min(limits) if limits else None

    def _compile(self, request: AssetRequest) -> CompiledFalImageRequest:
        profile = resolve_image_profile(
            model=self.model,
            reference_model=self.reference_model,
            requested=self.model_profile,
        )
        if profile.reference_argument and self.reference_argument != profile.reference_argument:
            raise FalImageProviderError(
                f"image model profile {profile.name!r} requires reference_argument "
                f"{profile.reference_argument!r}, got {self.reference_argument!r}"
            )
        if profile.reference_mode and self.reference_mode != profile.reference_mode:
            raise FalImageProviderError(
                f"image model profile {profile.name!r} requires reference_mode "
                f"{profile.reference_mode!r}, got {self.reference_mode!r}"
            )
        return compile_fal_image_request(
            request,
            model=self.model,
            reference_model=self.reference_model,
            profile=profile,
            generation_arguments=_request_generation_arguments(self.generation_arguments, request),
            configured_max_references=self._effective_max_reference_images(),
        )

    def _effective_max_reference_images(self) -> int | None:
        if self.reference_mode == "single":
            return 1
        if self.reference_mode != "list":
            raise FalImageProviderError("Fal reference_mode must be list or single")
        return None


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


def _reference_route(request: AssetRequest, *, max_reference_images: int | None) -> ReferenceRoute:
    if max_reference_images is not None and max_reference_images < 1:
        raise FalImageProviderError("Fal max_reference_images must be at least 1")
    by_character = _character_reference_images(request)
    if by_character:
        ordered_ids = tuple(dict.fromkeys((
            *_request_character_ids(request),
            *(character_id for character_id in by_character),
        )))
        selected: list[str] = []
        selected_by_character: dict[str, tuple[str, ...]] = {}
        for character_id in ordered_ids:
            references = by_character.get(character_id, ())
            if references and _has_reference_capacity(selected, max_reference_images):
                selected.append(references[0])
                selected_by_character[character_id] = (references[0],)
        base_references = _references(request)
        remaining_character_references = tuple(
            path
            for character_id in ordered_ids
            for path in by_character.get(character_id, ())[1:]
        )
        priority = (
            base_references,
            remaining_character_references,
        )
        all_candidates = tuple(dict.fromkeys((
            *(path for group in priority for path in group),
            *(path for paths in by_character.values() for path in paths),
        )))
        for path in all_candidates:
            if path in selected:
                continue
            if _has_reference_capacity(selected, max_reference_images):
                selected.append(path)
        return ReferenceRoute(
            reference_images=tuple(selected),
            selected_by_character=selected_by_character,
            dropped_reference_images=tuple(
                path for path in all_candidates if path not in selected
            ),
        )
    references = _references(request)
    selected = references if max_reference_images is None else references[:max_reference_images]
    return ReferenceRoute(
        reference_images=selected,
        selected_by_character={},
        dropped_reference_images=() if max_reference_images is None else references[max_reference_images:],
    )


def _has_reference_capacity(selected: list[str], max_reference_images: int | None) -> bool:
    return max_reference_images is None or len(selected) < max_reference_images


def _character_reference_images(request: AssetRequest) -> dict[str, tuple[str, ...]]:
    return {
        character_id: (reference,)
        for character_id, reference in zip(request.character_ids, request.reference_images)
        if character_id and reference
    }


def _select_character_references(
    request: AssetRequest,
    by_character: dict[str, tuple[str, ...]],
    *,
    max_reference_images: int | None,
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
        if _has_reference_capacity(selected, max_reference_images):
            selected.append(references[0])
            selected_by_character[character_id].append(references[0])
        else:
            dropped.append(references[0])

    for character_id in ordered_ids:
        for reference in by_character.get(character_id, ())[1:]:
            if _has_reference_capacity(selected, max_reference_images):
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
    return tuple(dict.fromkeys(request.character_ids))


def _references(request: AssetRequest) -> tuple[str, ...]:
    return tuple(dict.fromkeys(request.reference_images))


def _request_generation_arguments(
    provider_arguments: dict[str, Any] | None,
    request: AssetRequest,
) -> dict[str, Any]:
    arguments = dict(provider_arguments or {})
    request_arguments = request.metadata.get("generation_arguments")
    if isinstance(request_arguments, dict):
        arguments.update(request_arguments)
    width = _positive_int(request.metadata.get("width"))
    height = _positive_int(request.metadata.get("height"))
    if width is not None and height is not None:
        arguments["image_size"] = {"width": width, "height": height}
    return arguments


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, str) and value.strip().isdigit():
        parsed = int(value.strip())
        return parsed if parsed > 0 else None
    return None


def _image_remote_inputs(
    *,
    prompt: str,
    reference_images: tuple[str, ...],
    generation_arguments: dict[str, Any] | None,
    cache_metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "prompt": prompt,
        "reference_images": list(reference_images),
        "generation_arguments": generation_arguments or {},
        **(cache_metadata or {}),
    }


def _selected_by_character(compiled: CompiledFalImageRequest) -> dict[str, tuple[str, ...]]:
    selected: dict[str, tuple[str, ...]] = {}
    for reference in compiled.references:
        if reference.role == "character_identity" and reference.character_id:
            selected[reference.character_id] = (reference.path,)
    return selected


def _client_generate_image(
    client: FalImageClient,
    *,
    model: str,
    prompt: str,
    output_path: Path,
    reference_images: tuple[str, ...],
    generation_arguments: dict[str, Any],
    cache_metadata: dict[str, Any],
) -> dict[str, Any]:
    """Keep older deterministic test/client adapters source-compatible."""
    kwargs: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "output_path": output_path,
        "reference_images": reference_images,
        "generation_arguments": generation_arguments,
    }
    try:
        parameters = inspect.signature(client.generate_image).parameters
    except (TypeError, ValueError):
        parameters = {}
    if "cache_metadata" in parameters or any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in parameters.values()
    ):
        kwargs["cache_metadata"] = cache_metadata
    return client.generate_image(**kwargs)


def _required_references(request: AssetRequest) -> tuple[str, ...]:
    typed = normalized_references(request)
    required_typed = tuple(
        reference.path for reference in typed if reference.role == "character_identity"
    )
    if required_typed:
        return required_typed
    previous_frame_path = request.metadata.get("previous_frame_path")
    return tuple(
        path
        for path in request.reference_images
        if not isinstance(previous_frame_path, str) or path != previous_frame_path
    )

