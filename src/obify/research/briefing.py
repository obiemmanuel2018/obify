from __future__ import annotations

from typing import Any

from obify.domain import ResearchDossier


SUMMARY_LIMIT = 1800
SOURCE_LIMIT = 8
CLAIM_LIMIT = 12
UNCERTAINTY_LIMIT = 8
VISUAL_OPPORTUNITY_LIMIT = 8
SOURCE_NOTE_LIMIT = 280
CLAIM_TEXT_LIMIT = 420
CLAIM_NOTE_LIMIT = 240


def research_briefing(dossier: ResearchDossier | None) -> dict[str, Any] | None:
    """Compact, JSON-safe research packet for agents and diagnostics."""

    if dossier is None:
        return None
    claim_counts = {
        "verified": sum(1 for claim in dossier.claims if claim.status == "verified"),
        "uncertain": sum(1 for claim in dossier.claims if claim.status == "uncertain"),
        "unsupported": sum(1 for claim in dossier.claims if claim.status == "unsupported"),
    }
    return {
        "topic": dossier.topic,
        "summary": _trim(dossier.summary, SUMMARY_LIMIT),
        "status": dossier.metadata.get("status") or dossier.metadata.get("source") or "supplied",
        "source_count": len(dossier.sources),
        "claim_count": len(dossier.claims),
        "claim_counts": claim_counts,
        "preview_limits": {
            "sources": min(len(dossier.sources), SOURCE_LIMIT),
            "claims": min(len(dossier.claims), CLAIM_LIMIT),
            "note_chars": SOURCE_NOTE_LIMIT,
        },
        "sources": tuple(
            {
                "source_id": source.source_id,
                "title": source.title,
                "publisher": source.publisher,
                "published_at": source.published_at,
                "source_type": source.source_type,
                "notes": _trim(source.notes, SOURCE_NOTE_LIMIT),
            }
            for source in dossier.sources[:SOURCE_LIMIT]
        ),
        "claims": tuple(
            {
                "claim_id": claim.claim_id,
                "text": _trim(claim.text, CLAIM_TEXT_LIMIT),
                "status": claim.status,
                "source_ids": claim.source_ids,
                "notes": _trim(claim.notes, CLAIM_NOTE_LIMIT),
            }
            for claim in dossier.claims[:CLAIM_LIMIT]
        ),
        "uncertainties": tuple(_trim(item, 360) for item in dossier.uncertainties[:UNCERTAINTY_LIMIT]),
        "visual_opportunities": tuple(
            _trim(item, 320) for item in dossier.visual_opportunities[:VISUAL_OPPORTUNITY_LIMIT]
        ),
        "requirement": dossier.metadata.get("requirement"),
        "selected_opportunity_research_contract": dossier.metadata.get(
            "selected_opportunity_research_contract"
        ),
    }


def research_validation_issues(dossier: ResearchDossier, *, required: bool) -> tuple[str, ...]:
    """Return source-grounding issues that would weaken factual production."""

    issues: list[str] = []
    source_ids = {source.source_id for source in dossier.sources}
    if required and not dossier.sources:
        issues.append("required research dossier has no sources")
    if required and not dossier.claims:
        issues.append("required research dossier has no claims")
    if required and dossier.claims and not any(claim.status == "verified" and claim.source_ids for claim in dossier.claims):
        issues.append("required research dossier has no verified source-backed claims")
    for claim in dossier.claims:
        if claim.status != "unsupported" and not claim.source_ids:
            issues.append(f"claim {claim.claim_id} has no source_ids")
        unknown_ids = tuple(source_id for source_id in claim.source_ids if source_id not in source_ids)
        if unknown_ids:
            issues.append(f"claim {claim.claim_id} references unknown source_id(s): {', '.join(unknown_ids)}")
    return tuple(issues)


def normalize_source_notes(notes: object, dossier: ResearchDossier | None) -> dict[str, tuple[str, ...]]:
    """Bind loose source notes to known claim/source IDs when possible."""

    raw_notes = _string_tuple(notes)
    if dossier is None or not raw_notes:
        return {"source_notes": raw_notes, "source_ids": (), "claim_ids": ()}
    source_ids: list[str] = []
    claim_ids: list[str] = []
    for note in raw_notes:
        normalized = _normalize_text(note)
        for source in dossier.sources:
            if source.source_id == note or _normalize_text(source.source_id) in normalized or _normalize_text(source.title) in normalized:
                source_ids.append(source.source_id)
        for claim in dossier.claims:
            if (
                claim.claim_id == note
                or _normalize_text(claim.claim_id) in normalized
                or _overlaps_meaningfully(normalized, _normalize_text(claim.text))
            ):
                claim_ids.append(claim.claim_id)
                source_ids.extend(claim.source_ids)
    return {
        "source_notes": raw_notes,
        "source_ids": tuple(dict.fromkeys(source_ids)),
        "claim_ids": tuple(dict.fromkeys(claim_ids)),
    }


def _string_tuple(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()


def _normalize_text(value: str | None) -> str:
    return " ".join(str(value or "").lower().replace(":", " ").replace("-", " ").split())


def _trim(value: object, limit: int) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).replace("\ufeff", "").split())
    if not text:
        return None
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def _overlaps_meaningfully(left: str, right: str) -> bool:
    if not left or not right:
        return False
    if left in right or right in left:
        return True
    left_words = {word for word in left.split() if len(word) > 3}
    right_words = {word for word in right.split() if len(word) > 3}
    return len(left_words & right_words) >= 3
