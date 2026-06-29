from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from obify.domain import ResearchClaim, ResearchDossier


DEFAULT_MIN_ALIGNMENT_SCORE = 3


@dataclass(frozen=True)
class ClaimAlignmentResult:
    claim_ids: tuple[str, ...]
    source_ids: tuple[str, ...]
    status: str
    score: int
    dropped_claim_ids: tuple[str, ...] = ()
    candidate_claim_ids: tuple[str, ...] = ()

    @property
    def metadata(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "score": self.score,
            "claim_ids": self.claim_ids,
            "source_ids": self.source_ids,
            "dropped_claim_ids": self.dropped_claim_ids,
            "candidate_claim_ids": self.candidate_claim_ids,
        }


def align_claims_to_focus(
    dossier: ResearchDossier | None,
    focus_text: str,
    *,
    claim_ids: object = None,
    source_ids: object = None,
    min_score: int = DEFAULT_MIN_ALIGNMENT_SCORE,
    max_claims: int = 3,
) -> ClaimAlignmentResult:
    """Keep or repair claim_ids only when they semantically fit the target text."""

    requested_claim_ids = _string_tuple(claim_ids)
    requested_source_ids = _string_tuple(source_ids)
    if dossier is None or not dossier.claims:
        return ClaimAlignmentResult(
            claim_ids=requested_claim_ids,
            source_ids=requested_source_ids,
            status="not_checked",
            score=0,
        )

    claims_by_id = {claim.claim_id: claim for claim in dossier.claims if claim.status != "unsupported"}
    known_requested = tuple(claim_id for claim_id in requested_claim_ids if claim_id in claims_by_id)
    scored = tuple(_score_claim(claim, focus_text) for claim in claims_by_id.values())
    scored_by_id = {item[1].claim_id: item[0] for item in scored}
    kept = tuple(
        claim_id
        for claim_id in known_requested
        if _claim_passes_alignment(claims_by_id[claim_id], focus_text, min_score=min_score)
    )
    dropped = tuple(claim_id for claim_id in known_requested if claim_id not in kept)

    if kept:
        selected = kept[:max_claims]
        return ClaimAlignmentResult(
            claim_ids=selected,
            source_ids=_source_ids_for_claims(claims_by_id, selected, requested_source_ids),
            status="aligned" if not dropped else "partially_aligned",
            score=max(scored_by_id.get(claim_id, 0) for claim_id in selected),
            dropped_claim_ids=dropped,
            candidate_claim_ids=_top_candidate_ids(scored),
        )

    candidates = tuple(
        claim
        for score, claim in sorted(scored, key=lambda item: (item[0], item[1].status == "verified", item[1].claim_id), reverse=True)
        if claim.source_ids and _claim_passes_alignment(claim, focus_text, min_score=min_score)
    )
    if candidates:
        selected = tuple(claim.claim_id for claim in candidates[:max_claims])
        return ClaimAlignmentResult(
            claim_ids=selected,
            source_ids=_source_ids_for_claims(claims_by_id, selected, ()),
            status="repaired" if requested_claim_ids else "inferred",
            score=max(scored_by_id.get(claim_id, 0) for claim_id in selected),
            dropped_claim_ids=dropped or known_requested,
            candidate_claim_ids=_top_candidate_ids(scored),
        )

    return ClaimAlignmentResult(
        claim_ids=(),
        source_ids=(),
        status="unmatched" if requested_claim_ids else "missing",
        score=max((score for score, _claim in scored), default=0),
        dropped_claim_ids=dropped or known_requested,
        candidate_claim_ids=_top_candidate_ids(scored),
    )


def claim_alignment_issues(
    dossier: ResearchDossier | None,
    focus_text: str,
    *,
    claim_ids: object,
    min_score: int = DEFAULT_MIN_ALIGNMENT_SCORE,
) -> tuple[dict[str, Any], ...]:
    if dossier is None:
        return ()
    requested = _string_tuple(claim_ids)
    if not requested:
        return ()
    claims_by_id = {claim.claim_id: claim for claim in dossier.claims if claim.status != "unsupported"}
    issues: list[dict[str, Any]] = []
    for claim_id in requested:
        claim = claims_by_id.get(claim_id)
        if claim is None:
            continue
        score = score_claim_text(claim, focus_text)
        if not _claim_passes_alignment(claim, focus_text, min_score=min_score):
            issues.append(
                {
                    "claim_id": claim_id,
                    "score": score,
                    "claim_text": claim.text,
                    "candidate_claim_ids": _top_candidate_ids(tuple(_score_claim(item, focus_text) for item in claims_by_id.values())),
                }
            )
    return tuple(issues)


def score_claim_text(claim: ResearchClaim, focus_text: str) -> int:
    return _score_claim(claim, focus_text)[0]


def _score_claim(claim: ResearchClaim, focus_text: str) -> tuple[int, ResearchClaim]:
    focus_tokens = _tokens(focus_text)
    claim_tokens = _tokens(claim.text)
    note_tokens = _tokens(claim.notes)
    overlap = focus_tokens & claim_tokens
    score = len(overlap) * 2
    score += len(focus_tokens & note_tokens)
    score += _number_overlap_score(focus_text, claim.text)
    score += _phrase_bonus(focus_text, claim.text)
    return score, claim


def _claim_passes_alignment(claim: ResearchClaim, focus_text: str, *, min_score: int) -> bool:
    score, _claim = _score_claim(claim, focus_text)
    focus_tokens = _tokens(focus_text)
    claim_tokens = _tokens(claim.text)
    overlap_count = len(focus_tokens & claim_tokens)
    number_bonus = _number_overlap_score(focus_text, claim.text)
    phrase_bonus = _phrase_bonus(focus_text, claim.text)
    if number_bonus and score >= min_score:
        return True
    if len(claim_tokens) <= 6:
        return overlap_count >= 2 and score >= max(min_score, 4)
    return (overlap_count >= 3 and score >= max(min_score * 2, 6)) or (phrase_bonus >= 6 and overlap_count >= 2)


def _phrase_bonus(focus_text: str, claim_text: str) -> int:
    focus = _normalized_text(focus_text)
    claim = _normalized_text(claim_text)
    if not focus or not claim:
        return 0
    bonus = 0
    claim_phrases = _phrases(claim)
    for phrase in claim_phrases:
        if len(phrase.split()) >= 2 and phrase in focus:
            bonus += min(6, len(phrase.split()) * 2)
    return bonus


def _phrases(text: str) -> tuple[str, ...]:
    pieces = re.split(r"[,.;:()\-]+|\band\b|\bor\b|\bwith\b|\bby\b", text)
    return tuple(" ".join(piece.split()) for piece in pieces if len(piece.split()) >= 2)


def _number_overlap_score(focus_text: str, claim_text: str) -> int:
    focus_numbers = set(re.findall(r"\d+(?:\.\d+)?%?", focus_text))
    claim_numbers = set(re.findall(r"\d+(?:\.\d+)?%?", claim_text))
    return len(focus_numbers & claim_numbers) * 3


def _source_ids_for_claims(
    claims_by_id: dict[str, ResearchClaim],
    claim_ids: tuple[str, ...],
    extra_source_ids: tuple[str, ...],
) -> tuple[str, ...]:
    source_ids: list[str] = []
    for claim_id in claim_ids:
        claim = claims_by_id.get(claim_id)
        if claim is not None:
            source_ids.extend(claim.source_ids)
    source_ids.extend(extra_source_ids)
    return tuple(dict.fromkeys(source_id for source_id in source_ids if source_id))


def _top_candidate_ids(scored: tuple[tuple[int, ResearchClaim], ...], *, limit: int = 5) -> tuple[str, ...]:
    ranked = sorted(scored, key=lambda item: (item[0], item[1].status == "verified", item[1].claim_id), reverse=True)
    return tuple(claim.claim_id for score, claim in ranked[:limit] if score > 0)


def _tokens(value: object) -> set[str]:
    if not value:
        return set()
    return {
        _stem(token)
        for token in re.findall(r"[a-z0-9]+", str(value).lower())
        if len(token) > 2 and token not in _STOP_WORDS
    }


def _stem(token: str) -> str:
    if token.endswith("ies") and len(token) > 4:
        return token[:-3] + "y"
    if token.endswith("ied") and len(token) > 4:
        return token[:-3] + "y"
    if token.endswith("ing") and len(token) > 6:
        return token[:-3]
    if token.endswith("ed") and len(token) > 5:
        return token[:-2]
    if token.endswith("s") and len(token) > 5:
        return token[:-1]
    return token


def _normalized_text(value: object) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(value or "").lower()))


def _string_tuple(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()


_STOP_WORDS = {
    "about",
    "after",
    "again",
    "against",
    "also",
    "another",
    "because",
    "before",
    "being",
    "between",
    "could",
    "every",
    "everything",
    "from",
    "have",
    "into",
    "just",
    "like",
    "many",
    "more",
    "most",
    "only",
    "other",
    "over",
    "some",
    "that",
    "their",
    "them",
    "then",
    "there",
    "these",
    "this",
    "those",
    "through",
    "what",
    "when",
    "where",
    "which",
    "while",
    "with",
    "without",
    "would",
    "your",
}
