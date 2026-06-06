from __future__ import annotations

from typing import Any

from obify.core.settings import Settings


def thumbnail_default_count(package: dict[str, Any]) -> int:
    settings = package.get("publishing_settings")
    if not isinstance(settings, dict):
        return 1
    thumbnail = settings.get("thumbnail")
    if not isinstance(thumbnail, dict):
        return 1
    try:
        return max(1, int(thumbnail.get("default_count") or 1))
    except (TypeError, ValueError):
        return 1


def thumbnail_model(settings: Settings, provider: str) -> str | None:
    if provider == "fal":
        return settings.generation.providers.fal.image_model
    return None


def thumbnail_variant_prompt(prompt: str, *, index: int, count: int) -> str:
    if count == 1:
        return prompt
    variants = {
        1: "Make this version the strongest emotional/cinematic option.",
        2: "Make this version the clearest search-friendly option.",
        3: "Make this version the most mysterious curiosity-driven option.",
    }
    fallback = "Explore a distinct, upload-worthy composition."
    return f"{prompt} Variant {index} of {count}: {variants.get(index, fallback)}"
