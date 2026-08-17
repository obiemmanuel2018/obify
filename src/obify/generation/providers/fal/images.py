"""Fal image-provider boundary with explicit character-reference routing."""

from __future__ import annotations
from dataclasses import dataclass, field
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


CHARACTER_REFERENCE_RULE = (
    "Character reference rule: use attached character image(s) only to preserve identity "
    "(same face, hairline, hair texture, age, facial geometry, build impression, and distinctive traits). "
    "For recurring characters, do not redesign the face, hairstyle, age, facial proportions, or body type "
    "between shots, including partial-face, profile, insert, and hidden-face compositions. The scene's "
    "appearance contract controls wardrobe, dirt, injuries, props, pose, expression, gaze, lighting, "
    "camera, and action. Never show, redraw, collage, panel, grid, or pin the reference image itself; "
    "reference media are invisible production guides, not scene content."
)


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
    """Route normal and continuity-bound requests to the correct Fal model."""

    client: FalImageClient
    model: str
    reference_model: str | None = None
    max_reference_images: int | None = None
    reference_mode: str = "list"
    generation_arguments: dict[str, Any] | None = None
    name: str = "fal"

    def output_suffix(self, request: AssetRequest) -> str:
        return ".png"

    def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
        if request.kind != "image":
            raise FalImageProviderError(f"FalImageProvider cannot generate {request.kind!r} assets")
        route = _reference_route(request, max_reference_images=self._effective_max_reference_images())
        references = route.reference_images
        required_references = _required_references(request)
        missing_required = tuple(
            path for path in required_references if path not in references
        )
        if missing_required:
            raise FalImageProviderError(
                f"{request.request_id}: provider routing dropped required character reference(s): "
                + ", ".join(missing_required)
            )
        model = self.reference_model if references else self.model
        if references and not model:
            raise FalImageProviderError(
                f"{request.request_id}: references are bound but no Fal reference_model is configured"
            )
        if not model:
            raise FalImageProviderError("Fal image model is required")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        prompt = _prompt_with_character_reference_rule(request.prompt or "", references=references)
        prompt = _prompt_with_reference_manifest(prompt, request)
        generation_arguments = _request_generation_arguments(self.generation_arguments, request)
        response = self.client.generate_image(
            model=model,
            prompt=prompt,
            output_path=output_path,
            reference_images=references,
            generation_arguments=generation_arguments,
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
                "required_reference_images": required_references,
                "required_reference_images_delivered": tuple(
                    path for path in required_references if path in references
                ),
                "sequence_reference_images": _sequence_references(request),
                "sequence_reference_images_delivered": tuple(
                    path for path in _sequence_references(request) if path in references
                ),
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
                "character_reference_mode": "identity_only" if references else "none",
                "character_reference_rule_applied": bool(references),
                "generation_arguments": generation_arguments,
                "provider_response": response,
            },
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
        sequence_references = _sequence_references(request)
        base_references = _references(request)
        remaining_character_references = tuple(
            path
            for character_id in ordered_ids
            for path in by_character.get(character_id, ())[1:]
        )
        priority = (
            tuple(path for path in base_references if path not in sequence_references),
            remaining_character_references,
            sequence_references,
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


def _sequence_references(request: AssetRequest) -> tuple[str, ...]:
    raw = request.metadata.get("sequence_reference_images") or ()
    if isinstance(raw, str):
        raw = (raw,)
    if not isinstance(raw, (list, tuple)):
        raise FalImageProviderError(
            f"{request.request_id}: sequence_reference_images must be a list of paths"
        )
    return tuple(str(path).strip() for path in raw if str(path).strip())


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


def _prompt_with_character_reference_rule(prompt: str, *, references: tuple[str, ...]) -> str:
    if not references:
        return prompt
    scene_prompt = _scene_prompt_without_reference_rules(prompt)
    if not scene_prompt:
        return f"## Character Reference Rules\n{CHARACTER_REFERENCE_RULE}"
    return f"## Scene Prompt\n{scene_prompt}\n\n## Character Reference Rules\n{CHARACTER_REFERENCE_RULE}"


def _scene_prompt_without_reference_rules(prompt: str) -> str:
    cleaned = prompt.strip()
    lowered = cleaned.lower()
    starts = tuple(
        index
        for marker in (
            "## character reference rules",
            "### character reference rules",
            "character reference rules:",
            "character reference rule:",
        )
        if (index := lowered.find(marker)) >= 0
    )
    if starts:
        cleaned = cleaned[: min(starts)].strip()
        lowered = cleaned.lower()
    for marker in ("## scene prompt", "### scene prompt", "scene prompt:"):
        if lowered.startswith(marker):
            return cleaned[len(marker) :].lstrip(" \t\r\n:-")
    return cleaned


def _image_remote_inputs(
    *,
    prompt: str,
    reference_images: tuple[str, ...],
    generation_arguments: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "prompt": prompt,
        "reference_images": list(reference_images),
        "generation_arguments": generation_arguments or {},
    }


def _required_references(request: AssetRequest) -> tuple[str, ...]:
    raw = request.metadata.get("required_reference_images") or ()
    if isinstance(raw, str):
        raw = (raw,)
    if not isinstance(raw, (list, tuple)):
        raise FalImageProviderError(
            f"{request.request_id}: required_reference_images must be a list of paths"
        )
    return tuple(str(path).strip() for path in raw if str(path).strip())


def _prompt_with_reference_manifest(prompt: str, request: AssetRequest) -> str:
    manifest = request.metadata.get("reference_manifest") or ()
    if isinstance(manifest, str):
        manifest = (manifest,)
    ensembles = request.metadata.get("ensemble_profiles") or ()
    sections = [prompt]
    if isinstance(manifest, (list, tuple)) and manifest:
        sections.append(
            "## Ordered Reference Manifest\n"
            + "\n".join(str(item) for item in manifest if str(item).strip())
        )
    if isinstance(ensembles, (list, tuple)) and ensembles:
        sections.append(
            "## Ensemble Population Rules\n"
            "Anonymous background ensembles must contain clearly different people with varied "
            "ages, facial structures, hair, and builds. Do not clone faces or leak a named "
            "character identity into the crowd."
        )
    return "\n\n".join(section for section in sections if section)
