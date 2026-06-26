from __future__ import annotations

from dataclasses import dataclass

from obify.domain import ResearchClaim, ResearchDossier, ResearchSource
from obify.research.briefing import research_validation_issues


@dataclass(frozen=True)
class ResearchNormalizerOptions:
    """Controls conservative source-grounding normalization."""

    max_claims: int = 12


def normalize_research_dossier(
    dossier: ResearchDossier,
    *,
    options: ResearchNormalizerOptions | None = None,
) -> ResearchDossier:
    """Convert discovery/deep research material into Obify's final dossier contract."""

    options = options or ResearchNormalizerOptions()
    sources, source_id_map = _normalize_sources(dossier.sources)
    claims = _normalize_claims(dossier.claims, source_id_map, max_claims=options.max_claims)
    if len(_source_backed_claims(claims)) < options.max_claims:
        claims = _append_source_note_claims(
            claims,
            sources,
            max_claims=options.max_claims,
        )
    normalized = ResearchDossier(
        topic=dossier.topic,
        summary=dossier.summary,
        sources=sources,
        claims=claims,
        timeline=dossier.timeline,
        quotes=dossier.quotes,
        uncertainties=_normalized_uncertainties(dossier, claims),
        visual_opportunities=_visual_opportunities(dossier, claims),
        metadata={
            **dossier.metadata,
            "source": "normalized",
            "normalizer": "obify.v2.research.normalizer",
            "previous_status": dossier.metadata.get("status"),
            "dossier_role": "source_grounded",
        },
    )
    issues = research_validation_issues(normalized, required=True)
    status = "ready" if not issues else "needs_sources"
    return ResearchDossier(
        topic=normalized.topic,
        summary=normalized.summary,
        sources=normalized.sources,
        claims=normalized.claims,
        timeline=normalized.timeline,
        quotes=normalized.quotes,
        uncertainties=normalized.uncertainties,
        visual_opportunities=normalized.visual_opportunities,
        metadata={**normalized.metadata, "status": status, "validation_issues": issues},
    )


def _normalize_sources(sources: tuple[ResearchSource, ...]) -> tuple[tuple[ResearchSource, ...], dict[str, str]]:
    normalized: list[ResearchSource] = []
    source_id_map: dict[str, str] = {}
    seen_keys: set[str] = set()
    seen_ids: set[str] = set()
    for source in sources:
        key = _source_key(source)
        if key in seen_keys:
            if source.source_id in source_id_map:
                continue
            source_id_map[source.source_id] = _source_id_for_key(normalized, key)
            continue
        seen_keys.add(key)
        source_id = _stable_source_id(source.source_id, seen_ids, len(normalized) + 1)
        seen_ids.add(source_id)
        source_id_map[source.source_id] = source_id
        normalized.append(
            ResearchSource(
                source_id=source_id,
                title=source.title or f"Source {len(normalized) + 1}",
                url=source.url,
                publisher=source.publisher,
                published_at=source.published_at,
                source_type=source.source_type or "web",
                notes=source.notes,
            )
        )
    return tuple(normalized), source_id_map


def _normalize_claims(
    claims: tuple[ResearchClaim, ...],
    source_id_map: dict[str, str],
    *,
    max_claims: int,
) -> tuple[ResearchClaim, ...]:
    normalized: list[ResearchClaim] = []
    seen_text: set[str] = set()
    for claim in claims:
        if len(normalized) >= max_claims:
            break
        text = _clean_claim_text(claim.text)
        if not text:
            continue
        key = _normalize_text(text)
        if key in seen_text:
            continue
        source_ids = tuple(
            dict.fromkeys(source_id_map[source_id] for source_id in claim.source_ids if source_id in source_id_map)
        )
        status = claim.status if source_ids or claim.status == "unsupported" else "uncertain"
        notes = claim.notes
        if not source_ids and claim.status != "unsupported":
            notes = _join_notes(notes, "No matching source_id survived normalization.")
        normalized.append(
            ResearchClaim(
                claim_id=f"claim-{len(normalized) + 1:03d}",
                text=text,
                status=status,
                source_ids=source_ids,
                notes=notes,
            )
        )
        seen_text.add(key)
    return tuple(normalized)


def _append_source_note_claims(
    claims: tuple[ResearchClaim, ...],
    sources: tuple[ResearchSource, ...],
    *,
    max_claims: int,
) -> tuple[ResearchClaim, ...]:
    normalized = list(claims)
    seen_text = {_normalize_text(claim.text) for claim in claims}
    for source in sources:
        if len(normalized) >= max_claims:
            break
        text = _claim_from_source_notes(source)
        if not text:
            continue
        key = _normalize_text(text)
        if key in seen_text:
            continue
        normalized.append(
            ResearchClaim(
                claim_id=f"claim-{len(normalized) + 1:03d}",
                text=text,
                status="verified",
                source_ids=(source.source_id,),
                notes=f"Extracted from source notes: {source.title}",
            )
        )
        seen_text.add(key)
    return tuple(normalized)


def _normalized_uncertainties(
    dossier: ResearchDossier,
    claims: tuple[ResearchClaim, ...],
) -> tuple[str, ...]:
    uncertainties = list(dossier.uncertainties)
    if not _source_backed_claims(claims):
        uncertainties.append("No source-backed claims could be extracted from the supplied research material.")
    if dossier.metadata.get("status") in {"needs_synthesis", "needs_normalization"}:
        uncertainties.append("Intermediate research was normalized by Obify; review before final publish approval.")
    return tuple(dict.fromkeys(item for item in uncertainties if item))


def _visual_opportunities(
    dossier: ResearchDossier,
    claims: tuple[ResearchClaim, ...],
) -> tuple[str, ...]:
    if dossier.visual_opportunities:
        return dossier.visual_opportunities
    if not claims:
        return ()
    return (f"Create visuals that illustrate the source-backed claims for {dossier.topic}.",)


def _source_backed_claims(claims: tuple[ResearchClaim, ...]) -> tuple[ResearchClaim, ...]:
    return tuple(claim for claim in claims if claim.status == "verified" and claim.source_ids)


def _claim_from_source_notes(source: ResearchSource) -> str | None:
    notes = _clean_claim_text(source.notes or "")
    if not notes:
        return None
    sentence = _first_sentence(notes)
    if len(sentence.split()) < 4:
        return None
    return sentence


def _first_sentence(text: str) -> str:
    for separator in (". ", "? ", "! ", "\n"):
        if separator in text:
            return text.split(separator, 1)[0].strip().rstrip(".?!") + "."
    return text.strip()


def _stable_source_id(source_id: str, seen_ids: set[str], index: int) -> str:
    cleaned = source_id.strip() if source_id else ""
    if cleaned and cleaned not in seen_ids:
        return cleaned
    candidate = f"src-{index:03d}"
    while candidate in seen_ids:
        index += 1
        candidate = f"src-{index:03d}"
    return candidate


def _source_id_for_key(sources: list[ResearchSource], key: str) -> str:
    for source in sources:
        if _source_key(source) == key:
            return source.source_id
    return ""


def _source_key(source: ResearchSource) -> str:
    return _normalize_text(source.url or source.title or source.source_id)


def _clean_claim_text(value: str | None) -> str:
    return " ".join(str(value or "").replace("\n", " ").split()).strip()


def _normalize_text(value: str) -> str:
    return " ".join(value.lower().strip().split())


def _join_notes(*notes: str | None) -> str | None:
    joined = " ".join(note.strip() for note in notes if note and note.strip())
    return joined or None
