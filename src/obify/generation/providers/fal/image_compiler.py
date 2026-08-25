"""Compile provider-neutral image intent into one Fal model request."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any

from obify.domain import AssetReference, AssetRequest
from obify.generation.providers.fal.errors import FalImageProviderError

from .image_profiles import FalImageModelProfile


@dataclass(frozen=True)
class CompiledFalImageRequest:
    model: str
    prompt: str
    reference_images: tuple[str, ...]
    references: tuple[AssetReference, ...]
    dropped_references: tuple[AssetReference, ...]
    generation_arguments: dict[str, Any]
    profile: FalImageModelProfile
    fingerprint: str

    @property
    def metadata(self) -> dict[str, Any]:
        return {
            "image_model": self.model,
            "image_model_profile": self.profile.name,
            "image_model_profile_version": self.profile.version,
            "image_generation_fingerprint": self.fingerprint,
            "selected_references": tuple(
                _reference_metadata(reference, index=index)
                for index, reference in enumerate(self.references, start=1)
            ),
            "dropped_references": tuple(
                _reference_metadata(reference) for reference in self.dropped_references
            ),
            "reference_diagnostics": tuple(
                {
                    "code": "reference_dropped_for_model_capability",
                    **_reference_metadata(reference),
                }
                for reference in self.dropped_references
            ),
            "effective_generation_arguments": self.generation_arguments,
        }


def compile_fal_image_request(
    request: AssetRequest,
    *,
    model: str,
    reference_model: str | None,
    profile: FalImageModelProfile,
    generation_arguments: dict[str, Any] | None,
    configured_max_references: int | None,
) -> CompiledFalImageRequest:
    """Apply model capabilities without leaking them into visual planning."""
    references = normalized_references(request)
    selected, dropped = _select_references(
        references,
        profile=profile,
        configured_max_references=configured_max_references,
    )
    if selected and not profile.supports_references:
        dropped = (*dropped, *selected)
        selected = ()
    if selected and not reference_model and profile.name == "generic_fal":
        # Unknown Fal models are prompt-only unless the channel explicitly
        # provides an edit endpoint that can accept image URLs.
        dropped = (*dropped, *selected)
        selected = ()
    endpoint = reference_model if selected else model
    if selected and not endpoint:
        raise FalImageProviderError(
            f"{request.request_id}: image references require generation.image.reference_model"
        )
    if not endpoint:
        raise FalImageProviderError("Fal image model is required")
    arguments = _validated_arguments(generation_arguments, profile=profile)
    # Keep the saved shot prompt clean, then add the style once at the provider boundary.
    # The fallback preserves compatibility with older requests that lack provider_prompt.
    provider_prompt = request.metadata.get("provider_prompt")
    prompt = _with_reference_briefing(
        _with_visual_style(
            provider_prompt if isinstance(provider_prompt, str) else request.prompt,
            request,
        ),
        selected,
        style=profile.prompt_style,
    )
    fingerprint = _fingerprint(
        {
            "model": endpoint,
            "profile": profile.name,
            "profile_version": profile.version,
            "prompt": prompt,
            "references": [_reference_metadata(reference) for reference in selected],
            "arguments": arguments,
        }
    )
    return CompiledFalImageRequest(
        model=endpoint,
        prompt=prompt,
        reference_images=tuple(reference.path for reference in selected),
        references=selected,
        dropped_references=dropped,
        generation_arguments=arguments,
        profile=profile,
        fingerprint=fingerprint,
    )


def normalized_references(request: AssetRequest) -> tuple[AssetReference, ...]:
    """Read typed requests first and infer roles for pre-migration asset plans."""
    selected: list[AssetReference] = []
    seen: set[str] = set()

    def add(reference: AssetReference) -> None:
        if reference.path and reference.path not in seen:
            selected.append(reference)
            seen.add(reference.path)

    for reference in request.references:
        add(reference)
    if request.references:
        for path in request.reference_images:
            add(AssetReference(path=path, role="style"))
        return tuple(selected)

    previous_path = request.metadata.get("previous_frame_path")
    character_paths = dict(zip(request.character_ids, request.reference_images))
    for path in request.reference_images:
        if path == previous_path:
            add(AssetReference(path=path, role="previous_frame"))
            continue
        character_id = next((key for key, value in character_paths.items() if value == path), None)
        add(
            AssetReference(
                path=path,
                role="character_identity" if character_id else "style",
                character_id=character_id,
            )
        )
    return tuple(selected)


def _select_references(
    references: tuple[AssetReference, ...],
    *,
    profile: FalImageModelProfile,
    configured_max_references: int | None,
) -> tuple[tuple[AssetReference, ...], tuple[AssetReference, ...]]:
    limit_candidates = (profile.max_reference_images, configured_max_references)
    limits = tuple(limit for limit in limit_candidates if limit is not None)
    max_count = min(limits) if limits else None
    priority = {"character_identity": 0, "style": 1, "previous_frame": 2}
    ranked = sorted(enumerate(references), key=lambda item: (priority[item[1].role], item[0]))
    selected: list[AssetReference] = []
    dropped: list[AssetReference] = []
    used_megapixels = 0.0
    for _, reference in ranked:
        if max_count is not None and len(selected) >= max_count:
            dropped.append(reference)
            continue
        megapixels = _image_megapixels(reference.path)
        if (
            megapixels is not None
            and profile.max_input_megapixels is not None
            and used_megapixels + megapixels > profile.max_input_megapixels
        ):
            dropped.append(reference)
            continue
        selected.append(reference)
        if megapixels is not None:
            used_megapixels += megapixels
    return tuple(selected), tuple(dropped)


def _image_megapixels(path: str) -> float | None:
    try:
        from PIL import Image

        with Image.open(Path(path)) as image:
            width, height = image.size
        return (width * height) / 1_000_000
    except (ImportError, OSError, ValueError):
        return None


def _validated_arguments(
    arguments: dict[str, Any] | None, *, profile: FalImageModelProfile
) -> dict[str, Any]:
    result = dict(arguments or {})
    unsupported = sorted(key for key in result if key not in profile.valid_arguments)
    if unsupported:
        names = ", ".join(unsupported)
        raise FalImageProviderError(
            f"generation.image.arguments {names} are not supported by image model profile "
            f"{profile.name!r}"
        )
    return result


def _with_reference_briefing(
    prompt: str | None, references: tuple[AssetReference, ...], *, style: str
) -> str:
    # Fal should receive the concise visual direction and the references only.
    # Provider style locks and long authority instructions make image prompts noisy.
    base = _without_legacy_reference_rules((prompt or "").strip())
    if not references:
        return base
    if style == "indexed":
        labels = "; ".join(
            f"image {index} is {_role_label(reference)}"
            for index, reference in enumerate(references, start=1)
        )
    elif style == "plain":
        labels = "; ".join(
            f"the {_ordinal(index)} reference is {_role_label(reference)}"
            for index, reference in enumerate(references, start=1)
        )
    else:
        labels = "; ".join(_role_label(reference) for reference in references)
    return f"{base}\n\nREFERENCES: {labels}.".strip()


def _with_visual_style(prompt: str | None, request: AssetRequest) -> str:
    """Add the channel style exactly once at the Fal provider boundary."""
    base = (prompt or "").strip()
    style = request.metadata.get("visual_style_lock")
    if not isinstance(style, str) or not style.strip():
        return base
    return f"{base}\n\nSTYLE: {style.strip()}".strip()


def _without_legacy_reference_rules(prompt: str) -> str:
    """Drop an old provider-only section while preserving the actual scene prompt."""
    marker = "## Character Reference Rules"
    if marker not in prompt:
        return prompt
    before, after = prompt.split(marker, 1)
    next_section = after.find("\n## ")
    return (before + (after[next_section + 1 :] if next_section >= 0 else "")).strip()


def _role_label(reference: AssetReference) -> str:
    if reference.role == "character_identity":
        name = f" character identity for {reference.character_id}" if reference.character_id else " character identity"
        return name.strip()
    if reference.role == "previous_frame":
        return "the previous-frame continuity guide"
    return "a visual style reference"


def _ordinal(index: int) -> str:
    return {1: "first", 2: "second", 3: "third"}.get(index, f"reference {index}")


def _reference_metadata(reference: AssetReference, *, index: int | None = None) -> dict[str, str | int | None]:
    return {
        "index": index,
        "path": reference.path,
        "role": reference.role,
        "character_id": reference.character_id,
    }


def _fingerprint(value: dict[str, Any]) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
