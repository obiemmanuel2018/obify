from __future__ import annotations

from typing import Any

from obify.generation.providers.fal.errors import FalClientError


def image_arguments(
    *,
    prompt: str,
    reference_urls: tuple[str, ...] = (),
    reference_argument: str = "image_urls",
    reference_mode: str = "list",
    generation_arguments: dict[str, Any] | None = None,
) -> dict[str, Any]:
    arguments: dict[str, Any] = _validated_generation_arguments(
        generation_arguments,
        reference_argument=reference_argument,
    )
    arguments["prompt"] = prompt
    if not reference_urls:
        return arguments
    if not isinstance(reference_argument, str) or not reference_argument.strip():
        raise FalClientError("Fal reference_argument must be a non-empty string")
    if reference_mode == "single":
        arguments[reference_argument.strip()] = reference_urls[0]
    elif reference_mode == "list":
        arguments[reference_argument.strip()] = list(reference_urls)
    else:
        raise FalClientError("Fal reference_mode must be list or single")
    return arguments


def _validated_generation_arguments(
    generation_arguments: dict[str, Any] | None,
    *,
    reference_argument: str,
) -> dict[str, Any]:
    if generation_arguments is None:
        return {}
    if not isinstance(generation_arguments, dict):
        raise FalClientError("Fal generation arguments must be a mapping")
    reserved = {"prompt"}
    if isinstance(reference_argument, str) and reference_argument.strip():
        reserved.add(reference_argument.strip())
    arguments: dict[str, Any] = {}
    for key, value in generation_arguments.items():
        if not isinstance(key, str) or not key.strip():
            raise FalClientError("Fal generation argument keys must be non-empty strings")
        normalized = key.strip()
        if normalized in reserved:
            raise FalClientError(f"Fal generation arguments cannot override {normalized!r}")
        arguments[normalized] = value
    return arguments


def image_to_video_arguments(
    *,
    image_url: str,
    prompt: str,
    negative_prompt: str | None = None,
) -> dict[str, Any]:
    if not isinstance(image_url, str) or not image_url.startswith(("http://", "https://", "data:")):
        raise FalClientError("Fal image-to-video input image_url must be a public URL or data URI")
    arguments: dict[str, Any] = {"image_url": image_url, "prompt": prompt}
    if negative_prompt:
        arguments["negative_prompt"] = negative_prompt
    return arguments
