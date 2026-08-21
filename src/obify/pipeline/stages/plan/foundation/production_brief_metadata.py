from __future__ import annotations

from typing import Any


def _first_sentence(text: str) -> str:
    sentence = text.strip().split(".", 1)[0].strip()
    return sentence or text.strip()


def _string_or_none(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def creative_brief_metadata(
    intent: dict[str, Any], *, fallback_title: str, fallback_premise: str
) -> dict[str, str]:
    viewer_promise = (
        _string_or_none(intent.get("viewer_promise"))
        or _string_or_none(intent.get("hook"))
        or _first_sentence(fallback_premise)
    )
    click_trigger = _string_or_none(intent.get("click_trigger")) or viewer_promise
    title_angle = (
        _string_or_none(intent.get("title_angle"))
        or _string_or_none(intent.get("title"))
        or fallback_title
    )
    thumbnail_angle = _string_or_none(intent.get("thumbnail_angle")) or click_trigger
    visual_click_object = _string_or_none(intent.get("visual_click_object")) or visual_click_object_from_text(
        " ".join(
            item
            for item in (
                thumbnail_angle,
                _string_or_none(intent.get("premise")),
                fallback_premise,
            )
            if item
        )
    )
    retention_promise = _string_or_none(intent.get("retention_promise")) or viewer_promise
    return {
        "viewer_promise": viewer_promise,
        "click_trigger": click_trigger,
        "title_angle": title_angle,
        "thumbnail_angle": thumbnail_angle,
        "visual_click_object": visual_click_object,
        "retention_promise": retention_promise,
    }


def visual_click_object_from_text(value: str) -> str:
    text = str(value or "").strip()
    lowered = text.lower()
    if any(word in lowered for word in ("money", "salary", "paycheck", "rent", "cost", "tax", "$")):
        return "a concrete money object such as a receipt, bank balance, paycheck, or bill"
    if any(word in lowered for word in ("source", "record", "archive", "document", "evidence")):
        return "a concrete source artifact such as a document, record, map, or highlighted quote"
    sentence = _first_sentence(text)
    return sentence or "one concrete object that makes the viewer understand the promise instantly"


def research_status(research: Any) -> str:
    if research is None:
        return "not_supplied"
    return str(research.metadata.get("status") or research.metadata.get("source") or "supplied")
