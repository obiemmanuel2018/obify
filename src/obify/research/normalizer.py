from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

from obify.domain import ResearchClaim, ResearchDossier, ResearchSource
from obify.research.briefing import research_validation_issues


NORMALIZER_VERSION = 5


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
    source_candidates = _merge_source_candidates(
        dossier.sources,
        _sources_from_report(dossier.summary, start_index=len(dossier.sources) + 1),
    )
    sources, source_id_map = _normalize_sources(source_candidates)
    claims = _normalize_claims(dossier.claims, source_id_map, max_claims=options.max_claims)
    if len(_source_backed_claims(claims)) < options.max_claims:
        claims = _append_report_claims(
            claims,
            sources,
            dossier.summary,
            topic=dossier.topic,
            max_claims=options.max_claims,
        )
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
            "normalizer_version": NORMALIZER_VERSION,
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


def _merge_source_candidates(
    primary: tuple[ResearchSource, ...],
    discovered: tuple[ResearchSource, ...],
) -> tuple[ResearchSource, ...]:
    if not discovered:
        return primary
    return (*primary, *discovered)


def _sources_from_report(report: str | None, *, start_index: int = 1, max_sources: int = 48) -> tuple[ResearchSource, ...]:
    if not report:
        return ()
    sources: list[ResearchSource] = []
    seen_urls: set[str] = set()
    in_reference_section = False
    for line in report.splitlines():
        if re.match(r"^#{1,6}\s+(references|source notes|source urls|bibliography)\b", line.strip(), flags=re.IGNORECASE):
            in_reference_section = True
            continue
        for label, url in _markdown_links(line):
            clean_url = _clean_url(url)
            if not clean_url or clean_url in seen_urls:
                continue
            seen_urls.add(clean_url)
            sources.append(
                ResearchSource(
                    source_id=f"src-{start_index + len(sources):03d}",
                    title=_source_title_from_line(line, fallback=label or clean_url),
                    url=clean_url,
                    publisher=_publisher_from_url(clean_url),
                    source_type=_source_type_for_url(clean_url),
                    notes=_source_notes_from_line(line) if in_reference_section else None,
                )
            )
            if len(sources) >= max_sources:
                return tuple(sources)
        for url in _bare_urls(line):
            clean_url = _clean_url(url)
            if not clean_url or clean_url in seen_urls:
                continue
            seen_urls.add(clean_url)
            sources.append(
                ResearchSource(
                    source_id=f"src-{start_index + len(sources):03d}",
                    title=_source_title_from_line(line, fallback=clean_url),
                    url=clean_url,
                    publisher=_publisher_from_url(clean_url),
                    source_type=_source_type_for_url(clean_url),
                    notes=_source_notes_from_line(line) if in_reference_section else None,
                )
            )
            if len(sources) >= max_sources:
                return tuple(sources)
    return tuple(sources)


def _markdown_links(line: str) -> tuple[tuple[str, str], ...]:
    return tuple((label.strip(), url.strip()) for label, url in re.findall(r"\[([^\]]+)\]\((https?://[^)]+)\)", line))


def _bare_urls(line: str) -> tuple[str, ...]:
    without_markdown_urls = re.sub(r"\[[^\]]+\]\(https?://[^)]+\)", "", line)
    return tuple(match.group(0) for match in re.finditer(r"https?://[^\s)<>\]]+", without_markdown_urls))


def _clean_url(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = value.strip().rstrip(").,;]'\"")
    return cleaned if cleaned.startswith(("http://", "https://")) else None


def _source_title_from_line(line: str, *, fallback: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", line)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"^\s*(?:[-*]|\d+\.)\s*", "", text)
    text = re.sub(r"^Retrieved from\s+", "", text, flags=re.IGNORECASE)
    text = text.replace("**", "").replace("__", "").replace("`", "")
    text = _clean_claim_text(text).strip(" -:;,")
    if len(text.split()) >= 2:
        return text[:180]
    fallback = fallback.strip()
    return fallback[:180] if fallback else "Source"


def _source_notes_from_line(line: str) -> str | None:
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", line)
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"^\s*(?:[-*]|\d+\.)\s*", "", text)
    text = _clean_claim_text(text)
    return text[:500] if len(text.split()) >= 4 else None


def _publisher_from_url(url: str | None) -> str | None:
    if not url:
        return None
    host = urlparse(url).netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return host or None


def _source_type_for_url(url: str | None) -> str:
    if not url:
        return "web"
    lowered = url.lower()
    if lowered.endswith(".pdf") or ".pdf" in lowered:
        return "pdf"
    host = urlparse(url).netloc.lower()
    if any(value in host for value in ("gov", "edu", "who.int", "oecd.org", "ilo.org")):
        return "official"
    return "web"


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
        if key in seen_text or any(_same_claim_meaning(key, existing) for existing in seen_text):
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


def _same_claim_meaning(left: str, right: str) -> bool:
    if not left or not right:
        return False
    if left in right or right in left:
        return True
    left_words = {word for word in left.split() if len(word) > 4}
    right_words = {word for word in right.split() if len(word) > 4}
    return len(left_words & right_words) >= 4


def _append_report_claims(
    claims: tuple[ResearchClaim, ...],
    sources: tuple[ResearchSource, ...],
    report: str | None,
    *,
    topic: str,
    max_claims: int,
) -> tuple[ResearchClaim, ...]:
    if not report or not sources:
        return claims
    normalized = list(claims)
    seen_text = {_normalize_text(claim.text) for claim in claims}
    for raw_block in _claim_blocks_from_report(report):
        if len(normalized) >= max_claims:
            break
        source_ids = _source_ids_for_block(raw_block, sources)
        if not source_ids:
            continue
        text = _clean_report_claim(raw_block)
        if not _looks_like_claim(text):
            continue
        if _treats_working_title_as_entity(text, topic=topic, sources=sources, source_ids=source_ids):
            continue
        key = _normalize_text(text)
        if key in seen_text:
            continue
        normalized.append(
            ResearchClaim(
                claim_id=f"claim-{len(normalized) + 1:03d}",
                text=text,
                status="verified",
                source_ids=source_ids,
                notes="Extracted from cited deep-research report text.",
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
    notes = _clean_source_note_text(source.notes or "")
    if not notes:
        return None
    sentence = _first_sentence(notes)
    if len(sentence.split()) < 4:
        return None
    if _is_boilerplate_source_sentence(sentence):
        return None
    return sentence


def _first_sentence(text: str) -> str:
    for separator in (". ", "? ", "! ", "\n"):
        if separator in text:
            return text.split(separator, 1)[0].strip().rstrip(".?!") + "."
    return text.strip()


def _claim_blocks_from_report(report: str) -> tuple[str, ...]:
    body = _body_before_reference_sections(report)
    blocks: list[str] = []
    paragraph_lines: list[str] = []
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped:
            _append_paragraph_block(blocks, paragraph_lines)
            paragraph_lines = []
            continue
        if stripped.startswith("#"):
            _append_paragraph_block(blocks, paragraph_lines)
            paragraph_lines = []
            continue
        if stripped.startswith(("-", "*")) or re.match(r"^\d+\.\s+", stripped):
            _append_paragraph_block(blocks, paragraph_lines)
            paragraph_lines = []
            blocks.append(stripped)
            continue
        paragraph_lines.append(stripped)
    _append_paragraph_block(blocks, paragraph_lines)
    return tuple(block for block in blocks if "http://" in block or "https://" in block)


def _append_paragraph_block(blocks: list[str], lines: list[str]) -> None:
    if lines:
        blocks.append(" ".join(lines).strip())


def _body_before_reference_sections(report: str) -> str:
    for pattern in (r"\n##\s+References\b", r"\n##\s+Source URLs\b", r"\n#\s+References\b"):
        match = re.search(pattern, report, flags=re.IGNORECASE)
        if match:
            return report[: match.start()]
    return report


def _source_ids_for_block(block: str, sources: tuple[ResearchSource, ...]) -> tuple[str, ...]:
    source_ids: list[str] = []
    normalized_block = _normalize_url_text(block)
    for source in sources:
        if source.url and _normalize_url_text(source.url) in normalized_block:
            source_ids.append(source.source_id)
            continue
        title = _normalize_text(source.title)
        if title and title in _normalize_text(block):
            source_ids.append(source.source_id)
    return tuple(dict.fromkeys(source_ids))


def _clean_report_claim(block: str) -> str:
    cleaned = re.sub(r"\s*\(\[([^\]]+)\]\((https?://[^)]+)\)\)", "", block)
    cleaned = re.sub(r"\s*\((https?://[^)]+)\)", "", cleaned)
    cleaned = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1", cleaned)
    cleaned = re.sub(r"https?://\S+", "", cleaned)
    cleaned = re.sub(r"^\s*(?:[-*]|\d+\.)\s+", "", cleaned)
    cleaned = re.sub(r"^#{1,6}\s+", "", cleaned)
    cleaned = cleaned.replace("**", "").replace("__", "").replace("`", "")
    cleaned = _clean_claim_text(cleaned)
    sentence = _first_sentence(cleaned)
    if len(sentence.split()) >= 8:
        return sentence
    return cleaned


def _looks_like_claim(text: str) -> bool:
    if len(text.split()) < 8:
        return False
    lowered = text.lower()
    if lowered.startswith(("retrieved from", "source urls", "references")):
        return False
    production_phrases = (
        "the documentary will",
        "the episode will",
        "this episode will",
        "the report will",
        "the narrator will",
        "visual elements",
        "key visual moments",
        "production notes",
        "the final act will",
        "the investigation will",
    )
    if any(phrase in lowered for phrase in production_phrases):
        return False
    return any(character.isalpha() for character in text)


def _treats_working_title_as_entity(
    text: str,
    *,
    topic: str,
    sources: tuple[ResearchSource, ...],
    source_ids: tuple[str, ...],
) -> bool:
    variants = _topic_variants(topic)
    if not variants:
        return False
    normalized_text = _normalize_text(text)
    if not any(variant in normalized_text for variant in variants):
        return False
    return not any(_source_supports_topic(source, variants) for source in sources if source.source_id in source_ids)


def _topic_variants(topic: str) -> tuple[str, ...]:
    normalized = _normalize_text(topic)
    if len(normalized.split()) < 2:
        return ()
    variants = [normalized]
    for prefix in ("the ", "a ", "an "):
        if normalized.startswith(prefix):
            variants.append(normalized.removeprefix(prefix))
    return tuple(dict.fromkeys(variant for variant in variants if len(variant.split()) >= 2))


def _source_supports_topic(source: ResearchSource, variants: tuple[str, ...]) -> bool:
    haystack = _normalize_text(" ".join(str(value or "") for value in (source.title, source.url)))
    return any(variant in haystack for variant in variants)


def _clean_source_note_text(notes: str | None) -> str:
    text = _clean_claim_text(notes or "")
    content_marker = " Content: "
    if content_marker in text:
        text = text.split(content_marker, 1)[1].strip()
    text = re.sub(r"^Source:\s*", "", text)
    text = re.sub(r"^Title:\s*[^.?!]{0,180}\s+", "", text)
    text = text.replace(" Skip to Content ", " ")
    return _clean_claim_text(text)


def _is_boilerplate_source_sentence(sentence: str) -> bool:
    lowered = sentence.lower()
    boilerplate = (
        "about press copyright contact us creators advertise developers terms privacy policy",
        "google llc",
        "temporarily unavailable",
        "access denied",
        "log in",
        "sign up",
    )
    return any(value in lowered for value in boilerplate)


def _normalize_url_text(value: str) -> str:
    return value.strip().lower().rstrip(").,;]")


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
