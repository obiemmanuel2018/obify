from __future__ import annotations

from typing import Any, Literal

from obify.presentation.profiles import FormatProfile

NewsPresentationTone = Literal["general", "finance", "macro", "tech", "review"]

SUPPORTED_NEWS_TONES: tuple[NewsPresentationTone, ...] = (
    "general",
    "finance",
    "macro",
    "tech",
    "review",
)


def resolve_news_presentation_tone(profile: FormatProfile) -> NewsPresentationTone:
    """Resolve renderer-facing news tone from a format profile."""

    explicit = _string(profile.metadata.get("news_tone"))
    if explicit in SUPPORTED_NEWS_TONES:
        return explicit  # type: ignore[return-value]

    text = " ".join(
        item
        for item in (
            profile.id,
            explicit,
            _string(profile.metadata.get("tone")),
            _string(profile.metadata.get("content_profile")),
            _string(profile.metadata.get("channel_kind")),
            _string(profile.metadata.get("description")),
        )
        if item
    ).lower()

    if any(token in text for token in ("finance", "market", "earnings", "revenue", "margin")):
        return "finance"
    if any(token in text for token in ("macro", "econom", "policy", "geopolitical", "trade")):
        return "macro"
    if any(token in text for token in ("tech", "product", "chip", "device")):
        return "tech"
    if "review" in text:
        return "review"
    return "general"


def news_tone_metadata(profile: FormatProfile) -> dict[str, str]:
    tone = resolve_news_presentation_tone(profile)
    return {
        "news_tone": tone,
        "channel_kind": tone,
        "content_profile": tone,
    }


def _string(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""
