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


_FALLBACK_CONTEXT_MAX_CHARS = 12000
_FALLBACK_SOURCE_LIMIT = 20


def normalize_research_result(
    request: ResearchRequest,
    result: RawResearchResult,
) -> ResearchDossier:
    try:
        report = _report_text(result)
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
        referenced_sources = _referenced_sources(
            sources,
            claims=claims,
            quotes=quotes,
            media=media,
            conflicts=conflicts,
            report=report,
        )
        dossier_claims = claims or _report_source_claims(referenced_sources)
        return ResearchDossier(
            version=1,
            request=request,
            report=report,
            sources=referenced_sources,
            claims=dossier_claims,
            quotes=quotes,
            media_candidates=media,
            open_questions=tuple(result.open_questions),
            conflicts=conflicts,
            metadata={
                **result.metadata,
                "raw_source_count": len(sources),
                "dossier_source_count": len(referenced_sources),
                "derived_claim_count": len(dossier_claims) - len(claims),
                "report_fallback": not bool(result.report.strip()),
                "normalized_at": datetime.now(timezone.utc).isoformat(),
            },
        )
    except (ResearchDossierError, TypeError, ValueError) as exc:
        raise ResearchNormalizationError(f"could not normalize research result: {exc}") from exc


def _report_text(result: RawResearchResult) -> str:
    if result.report.strip():
        return result.report.strip()
    context = (result.context or "").strip()
    if not context and not result.sources:
        raise ResearchNormalizationError(
            "research provider returned no report, context, or sources"
        )
    parts = [
        "GPT Researcher did not return a written report. Obify preserved the retrieved research context for review.",
    ]
    if context:
        excerpt = context[:_FALLBACK_CONTEXT_MAX_CHARS].rstrip()
        if len(context) > _FALLBACK_CONTEXT_MAX_CHARS:
            excerpt += "\n\n[Retrieved context truncated.]"
        parts.extend(["", "## Retrieved Context", excerpt])
    if result.sources:
        parts.extend(["", "## Retrieved Sources"])
        for index, source in enumerate(result.sources[:_FALLBACK_SOURCE_LIMIT], start=1):
            title = _optional_text(source, "title", "name") or _optional_text(source, "url", "link") or "Untitled source"
            url = _optional_text(source, "url", "link")
            line = f"{index}. {title}"
            if url:
                line += f" - {url}"
            parts.append(line)
    return "\n".join(parts).strip()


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


def _referenced_sources(
    sources: tuple[ResearchSource, ...],
    *,
    claims: tuple[ResearchClaim, ...],
    quotes: tuple[ResearchQuote, ...],
    media: tuple[MediaCandidate, ...],
    conflicts: tuple[ResearchConflict, ...],
    report: str,
) -> tuple[ResearchSource, ...]:
    referenced_ids = {
        source_id
        for claim in claims
        for source_id in claim.source_ids
    }
    referenced_ids.update(quote.source_id for quote in quotes)
    referenced_ids.update(item.source_id for item in media if item.source_id)
    referenced_ids.update(
        source_id
        for conflict in conflicts
        for source_id in conflict.source_ids
    )

    report_text = report.lower()
    selected = []
    for source in sources:
        if source.id in referenced_ids or _source_appears_in_report(source, report_text):
            selected.append(source)
    return tuple(selected)


def _source_appears_in_report(source: ResearchSource, report_text: str) -> bool:
    if not report_text:
        return False
    values = (source.id, source.url, source.title)
    return any(value and value.lower() in report_text for value in values)


def _report_source_claims(sources: tuple[ResearchSource, ...]) -> tuple[ResearchClaim, ...]:
    return tuple(
        ResearchClaim(
            id=f"claim_{source.id}",
            text=f"The research report cites {source.title!r} as evidence for the reported update.",
            source_ids=(source.id,),
            status="supported",
            confidence="medium",
            requires_attribution=True,
            metadata={"derived_from": "report_source"},
        )
        for source in sources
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
