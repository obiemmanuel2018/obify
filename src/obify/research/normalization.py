from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from obify.research.models import (
    MediaCandidate,
    RawResearchResult,
    ResearchClaim,
    ResearchConflict,
    ResearchDossier,
    ResearchDossierError,
    ResearchQuote,
    ResearchRequest,
    ResearchSource,
)


class ResearchNormalizationError(ValueError):
    pass


def normalize_research_result(
    request: ResearchRequest,
    result: RawResearchResult,
) -> ResearchDossier:
    try:
        sources = tuple(
            _source(index, item)
            for index, item in enumerate(result.sources, start=1)
        )
        claims = tuple(
            _claim(index, item)
            for index, item in enumerate(result.claims, start=1)
        )
        quotes = tuple(
            _quote(index, item)
            for index, item in enumerate(result.quotes, start=1)
        )
        media = tuple(
            _media(index, item)
            for index, item in enumerate(result.media_candidates, start=1)
        )
        conflicts = tuple(
            _conflict(index, item)
            for index, item in enumerate(result.conflicts, start=1)
        )
        return ResearchDossier(
            version=1,
            request=request,
            report=result.report,
            sources=sources,
            claims=claims,
            quotes=quotes,
            media_candidates=media,
            open_questions=tuple(result.open_questions),
            conflicts=conflicts,
            metadata={
                **result.metadata,
                "normalized_at": datetime.now(timezone.utc).isoformat(),
            },
        )
    except (ResearchDossierError, TypeError, ValueError) as exc:
        raise ResearchNormalizationError(f"could not normalize research result: {exc}") from exc


def _source(index: int, item: dict[str, Any]) -> ResearchSource:
    return ResearchSource(
        id=_id(item, "source", index),
        url=_text(item, "url"),
        title=_text(item, "title"),
        publisher=_optional_text(item, "publisher"),
        published_at=_optional_text(item, "published_at"),
        retrieved_at=_optional_text(item, "retrieved_at"),
        source_type=_optional_text(item, "source_type") or "unknown",
        content_excerpt=_optional_text(item, "content_excerpt", "content"),
        metadata=_metadata(item),
    )


def _claim(index: int, item: dict[str, Any]) -> ResearchClaim:
    return ResearchClaim(
        id=_id(item, "claim", index),
        text=_text(item, "text"),
        source_ids=_text_tuple(item.get("source_ids")),
        status=_optional_text(item, "status") or "unverified",
        confidence=_optional_text(item, "confidence") or "medium",
        as_of=_optional_text(item, "as_of"),
        requires_attribution=bool(item.get("requires_attribution", False)),
        metadata=_metadata(item),
    )


def _quote(index: int, item: dict[str, Any]) -> ResearchQuote:
    return ResearchQuote(
        id=_id(item, "quote", index),
        text=_text(item, "text"),
        speaker=_optional_text(item, "speaker"),
        source_id=_text(item, "source_id"),
        metadata=_metadata(item),
    )


def _media(index: int, item: dict[str, Any]) -> MediaCandidate:
    return MediaCandidate(
        id=_id(item, "media", index),
        kind=_optional_text(item, "kind") or "image",
        url=_text(item, "url"),
        source_id=_optional_text(item, "source_id"),
        caption=_optional_text(item, "caption"),
        rights_status=_optional_text(item, "rights_status") or "unknown",
        usage=_optional_text(item, "usage") or "review_required",
        metadata=_metadata(item),
    )


def _conflict(index: int, item: dict[str, Any]) -> ResearchConflict:
    return ResearchConflict(
        id=_id(item, "conflict", index),
        summary=_text(item, "summary"),
        claim_ids=_text_tuple(item.get("claim_ids")),
        source_ids=_text_tuple(item.get("source_ids")),
        metadata=_metadata(item),
    )


def _id(item: dict[str, Any], prefix: str, index: int) -> str:
    return _optional_text(item, "id") or f"{prefix}_{index:02d}"


def _text(item: dict[str, Any], key: str) -> str:
    value = item.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ResearchNormalizationError(f"research item {key!r} must be a non-empty string")
    return value.strip()


def _optional_text(item: dict[str, Any], *keys: str) -> str | None:
    for key in keys:
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _text_tuple(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)) or not all(isinstance(item, str) for item in value):
        raise ResearchNormalizationError("research id references must be a list of strings")
    return tuple(item.strip() for item in value if item.strip())


def _metadata(item: dict[str, Any]) -> dict[str, Any]:
    value = item.get("metadata")
    return dict(value) if isinstance(value, dict) else {}
