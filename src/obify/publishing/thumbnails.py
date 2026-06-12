from __future__ import annotations

from typing import Any

from obify.core.settings import Settings

MAX_TEXT_OVERLAY_WORDS = 4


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


def thumbnail_variant_prompt(package: dict[str, Any], *, index: int, count: int) -> str:
    thumbnail = package.get("thumbnail") if isinstance(package.get("thumbnail"), dict) else {}
    prompt = str(thumbnail.get("prompt") or "").strip()
    text_overlay = clean_text_overlay(thumbnail.get("text_overlay"))
    text_layout = str(thumbnail.get("text_layout") or "").strip()
    visual_hook = str(thumbnail.get("visual_hook") or "").strip()
    focal_subject = str(thumbnail.get("focal_subject") or "").strip()
    one_second_emotion = str(thumbnail.get("one_second_emotion") or "").strip()
    color_contrast = str(thumbnail.get("color_contrast") or "").strip()
    forbidden = thumbnail.get("forbidden_visuals") or []
    forbidden_text = ", ".join(str(item).strip() for item in forbidden if str(item).strip())

    lines = [
        prompt,
        "",
        "YouTube thumbnail production rules:",
        "- 16:9 composition for a 1280x720 upload thumbnail.",
        "- One dominant focal subject, readable at 120x68 pixels.",
        "- One clear visual question or transformation, understood in under one second.",
        "- Strong foreground/background separation, high value contrast, and minimal clutter.",
        "- No watermark, no logos unless explicitly allowed, no misleading episode-inaccurate details.",
    ]
    if visual_hook:
        lines.append(f"- Visual hook: {visual_hook}.")
    if focal_subject:
        lines.append(f"- Focal subject: {focal_subject}; make it large and unmistakable.")
    if one_second_emotion:
        lines.append(f"- One-second emotion: {one_second_emotion}.")
    if color_contrast:
        lines.append(f"- Color/contrast direction: {color_contrast}.")
    if text_overlay:
        lines.extend(
            [
                f"- Reserve a clean text-safe area for the exact overlay: \"{text_overlay}\".",
                "- Do not render any text inside the generated image; the pipeline will add exact text afterward.",
            ]
        )
        if text_layout:
            lines.append(f"- Text layout: {text_layout}.")
    if forbidden_text:
        lines.append(f"- Avoid these forbidden visuals: {forbidden_text}.")

    variant_note = thumbnail_variant_direction(index=index, count=count)
    if variant_note:
        lines.extend(["", variant_note])
    return "\n".join(line for line in lines if line is not None).strip()


def thumbnail_variant_direction(*, index: int, count: int) -> str:
    if count == 1:
        return "Variant direction: strongest overall upload candidate; balance emotion, clarity, contrast, and curiosity."
    variants = {
        1: "Variant direction: face-left/text-right composition with the strongest one-second emotion.",
        2: "Variant direction: object or evidence close-up with the clearest search-friendly visual hook.",
        3: "Variant direction: before/after or consequence contrast with the most mysterious curiosity gap.",
        4: "Variant direction: bold centered focal subject with maximum mobile readability and minimal text area.",
        5: "Variant direction: diagonal action/tension composition with the most dramatic foreground/background separation.",
    }
    fallback = "Variant direction: explore a distinct upload-worthy composition, not a minor restyle."
    return f"Variant {index} of {count}: {variants.get(index, fallback)}"


def clean_text_overlay(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())


def text_overlay_word_count(value: Any) -> int:
    text = clean_text_overlay(value)
    return len(text.split()) if text else 0
