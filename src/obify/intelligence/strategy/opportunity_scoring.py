from __future__ import annotations

import re
from dataclasses import asdict, dataclass, replace
from difflib import SequenceMatcher
from typing import Any

from obify.domain import OpportunityScorecard, TopicOpportunity
from obify.intelligence.channel.channel_memory import ChannelMemory


POSITIVE_FACTORS = (
    "strategic_fit",
    "audience_demand",
    "packaging_strength",
    "channel_authority",
    "novelty",
    "retention_potential",
    "timeliness",
)

DEFAULT_OPPORTUNITY_WEIGHTS: dict[str, float] = {
    "strategic_fit": 0.25,
    "audience_demand": 0.20,
    "packaging_strength": 0.15,
    "channel_authority": 0.15,
    "novelty": 0.10,
    "retention_potential": 0.10,
    "timeliness": 0.05,
    "production_effort_penalty": 0.10,
    "saturation_risk_penalty": 0.20,
}

_COVERAGE_STOP_WORDS = {
    "about",
    "address",
    "broad",
    "but",
    "explain",
    "explained",
    "explaining",
    "not",
    "practical",
    "record",
    "records",
    "show",
    "shows",
    "than",
    "useful",
    "video",
    "videos",
    "viewer",
    "viewers",
    "want",
    "wants",
}

STOP_WORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "how",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "this",
    "to",
    "what",
    "when",
    "why",
    "with",
    "you",
    "your",
}
_COVERAGE_STOP_WORDS.update(STOP_WORDS)


@dataclass(frozen=True)
class TopicReference:
    reference_id: str
    text: str
    source: str
    coverage_text: str = ""


@dataclass(frozen=True)
class _CoverageAssessment:
    classification: str
    reference: TopicReference
    overlap: float
    differentiation_terms: tuple[str, ...]


class OpportunityScoringError(ValueError):
    """Raised when recommendation scoring configuration is invalid."""


def configured_opportunity_weights(value: Any) -> dict[str, float]:
    weights = dict(DEFAULT_OPPORTUNITY_WEIGHTS)
    if value is None:
        return weights
    if not isinstance(value, dict):
        raise OpportunityScoringError("intelligence.opportunity_weights must be a mapping.")
    for key, raw in value.items():
        if key not in weights:
            raise OpportunityScoringError(f"Unknown opportunity weight {key!r}.")
        if not isinstance(raw, (int, float)) or isinstance(raw, bool) or raw < 0:
            raise OpportunityScoringError(f"Opportunity weight {key!r} must be non-negative.")
        weights[key] = float(raw)
    if sum(weights[key] for key in POSITIVE_FACTORS) <= 0:
        raise OpportunityScoringError("At least one positive opportunity weight is required.")
    return weights


def score_topic_opportunity(
    opportunity: TopicOpportunity,
    *,
    memory: ChannelMemory,
    references: tuple[TopicReference, ...] = (),
    weights: dict[str, float] | None = None,
    duplicate_threshold: float = 0.82,
) -> tuple[TopicOpportunity, OpportunityScorecard]:
    """Score one opportunity using deterministic channel-relative evidence."""

    weights = configured_opportunity_weights(weights)
    candidate_text = _opportunity_text(opportunity)
    applicable_references = tuple(
        item for item in references if item.reference_id != opportunity.opportunity_id
    )
    strongest_reference, strongest_similarity = _strongest_reference(
        candidate_text,
        applicable_references,
    )
    coverage = _channel_content_coverage(opportunity, applicable_references)
    coverage_saturation = (
        coverage.overlap * 0.6
        if coverage is not None and coverage.classification in {"adjacent", "repeat"}
        else 0.0
    )
    saturation = max(strongest_similarity, coverage_saturation)
    component_scores: dict[str, float] = {}
    factors = {
        "strategic_fit": _strategic_fit(candidate_text, memory),
        "audience_demand": _audience_demand(candidate_text, opportunity, memory),
        "packaging_strength": _packaging_strength(opportunity),
        "channel_authority": _channel_authority(candidate_text, memory),
        "novelty": (
            1.0 - saturation if strongest_reference is not None or coverage is not None else None
        ),
        "retention_potential": _retention_potential(opportunity),
        "timeliness": _explicit_unit_value(opportunity.metadata.get("timeliness")),
    }
    for key, score in factors.items():
        if score is not None:
            component_scores[key] = _unit(score)
    unknown_factors = tuple(key for key in POSITIVE_FACTORS if key not in component_scores)
    known_weight = sum(weights[key] for key in component_scores)
    base_score = (
        sum(component_scores[key] * weights[key] for key in component_scores) / known_weight
        if known_weight > 0
        else 0.0
    )
    effort = _production_effort(opportunity)
    penalties = {
        **({"production_effort": effort} if effort is not None else {}),
        "saturation_risk": saturation,
    }
    overall = base_score
    if effort is not None:
        overall -= effort * weights["production_effort_penalty"]
    overall -= saturation * weights["saturation_risk_penalty"]
    duplicate = None
    duplicate_similarity = None
    if strongest_reference is not None and strongest_similarity >= duplicate_threshold:
        duplicate = strongest_reference
        duplicate_similarity = strongest_similarity
    elif coverage is not None and coverage.classification == "repeat":
        duplicate = coverage.reference
        duplicate_similarity = coverage.overlap
    if duplicate is not None:
        overall = 0.0
    total_positive_weight = sum(weights[key] for key in POSITIVE_FACTORS)
    confidence = known_weight / total_positive_weight if total_positive_weight else 0.0
    rationale = _rationale(
        component_scores,
        unknown_factors=unknown_factors,
        penalties=penalties,
        duplicate=duplicate,
        duplicate_similarity=duplicate_similarity,
        coverage=coverage,
    )
    scorecard = OpportunityScorecard(
        component_scores=component_scores,
        weights={key: weights[key] for key in (*POSITIVE_FACTORS, *weights) if key in weights},
        unknown_factors=unknown_factors,
        base_score=round(_unit(base_score), 4),
        penalties={key: round(_unit(value), 4) for key, value in penalties.items()},
        overall_score=round(_unit(overall), 4),
        confidence=round(_unit(confidence), 4),
        duplicate_of=duplicate.reference_id if duplicate else None,
        duplicate_similarity=(round(duplicate_similarity, 4) if duplicate_similarity else None),
        closest_reference_id=(
            strongest_reference.reference_id if strongest_reference is not None else None
        ),
        closest_reference_source=(
            strongest_reference.source if strongest_reference is not None else None
        ),
        closest_reference_similarity=(
            round(strongest_similarity, 4) if strongest_reference is not None else None
        ),
        coverage_classification=(coverage.classification if coverage is not None else None),
        coverage_reference_id=(coverage.reference.reference_id if coverage is not None else None),
        coverage_overlap=(round(coverage.overlap, 4) if coverage is not None else None),
        coverage_differentiation_terms=(
            coverage.differentiation_terms if coverage is not None else ()
        ),
        rationale=rationale,
    )
    original_rationale = opportunity.rationale.strip()
    combined_rationale = f"{original_rationale} {rationale}".strip()
    updated = replace(
        opportunity,
        scores=component_scores,
        overall_score=scorecard.overall_score,
        confidence=scorecard.confidence,
        rationale=combined_rationale,
        status="rejected" if duplicate is not None else opportunity.status,
        metadata={**opportunity.metadata, "scorecard": asdict(scorecard)},
    )
    return updated, scorecard


def topic_similarity(left: str, right: str) -> float:
    """Return stable lexical similarity for duplicate and fit checks."""

    left_normalized = _normalized_text(left)
    right_normalized = _normalized_text(right)
    if not left_normalized or not right_normalized:
        return 0.0
    left_tokens = set(_tokens(left_normalized))
    right_tokens = set(_tokens(right_normalized))
    union = left_tokens | right_tokens
    jaccard = len(left_tokens & right_tokens) / len(union) if union else 0.0
    sequence = SequenceMatcher(None, left_normalized, right_normalized).ratio()
    return _unit(max(jaccard, sequence))


def _strategic_fit(text: str, memory: ChannelMemory) -> float | None:
    references = (
        memory.strategy.channel_promise,
        *memory.strategy.content_pillars,
        *memory.strategy.priorities,
        *(item.topic for item in memory.topics if item.status in {"active", "experimental"}),
    )
    values = [topic_similarity(text, item) for item in references if item]
    return max(values) if values else None


def _audience_demand(
    text: str,
    opportunity: TopicOpportunity,
    memory: ChannelMemory,
) -> float | None:
    values = [
        topic_similarity(text, item.question)
        for item in memory.audience_questions
        if item.status == "accepted"
    ]
    for key in ("provider_score", "topic_priority", "audience_demand"):
        explicit = _explicit_unit_value(opportunity.metadata.get(key))
        if explicit is not None:
            values.append(explicit)
    return max(values) if values else None


def _packaging_strength(opportunity: TopicOpportunity) -> float:
    title = opportunity.title_directions[0] if opportunity.title_directions else opportunity.topic
    words = _tokens(title)
    lowered = title.lower()
    score = 0.2
    if len(words) >= 4:
        score += 0.15
    if len(words) >= 7:
        score += 0.1
    if re.search(r"\d", title):
        score += 0.15
    if any(term in lowered for term in ("cost", "lose", "hidden", "real", "more", "less")):
        score += 0.15
    if any(term in lowered for term in ("why", "how", "what happens", "the truth")):
        score += 0.1
    if opportunity.click_trigger:
        score += 0.1
    if opportunity.thumbnail_concept:
        score += 0.1
    return _unit(score)


def _channel_authority(text: str, memory: ChannelMemory) -> float | None:
    references = (
        *memory.strategy.content_pillars,
        *(item.topic for item in memory.topics if item.status == "active"),
    )
    values = [topic_similarity(text, item) for item in references if item]
    return max(values) if values else None


def _retention_potential(opportunity: TopicOpportunity) -> float | None:
    signals = (
        opportunity.angle,
        opportunity.viewer_tension,
        opportunity.viewer_promise,
        opportunity.payoff,
        opportunity.opening_contract,
    )
    present = sum(bool(item.strip()) for item in signals)
    if present == 0:
        return None
    return _unit(0.25 + present * 0.15 + min(len(opportunity.retention_spine), 3) * 0.05)


def _production_effort(opportunity: TopicOpportunity) -> float | None:
    explicit = _explicit_unit_value(opportunity.metadata.get("production_effort"))
    if explicit is not None:
        return explicit
    source_urls = opportunity.metadata.get("source_urls")
    if isinstance(source_urls, (list, tuple)) and source_urls:
        return 0.1
    if opportunity.metadata.get("candidate_source") == "topic_map":
        return 0.25
    return None


def _channel_content_coverage(
    opportunity: TopicOpportunity,
    references: tuple[TopicReference, ...],
) -> _CoverageAssessment | None:
    own_references = tuple(
        reference
        for reference in references
        if reference.source in {"own_channel_upload", "episode", "creator_backlog"}
        and reference.coverage_text.strip()
    )
    if not own_references:
        return None
    topic_terms = _coverage_terms(opportunity.topic)
    full_terms = _coverage_terms(" ".join((opportunity.topic, opportunity.angle)))
    if not topic_terms:
        return None

    assessments: list[tuple[float, float, TopicReference, tuple[str, ...]]] = []
    for reference in own_references:
        reference_terms = _coverage_terms(reference.coverage_text)
        topic_overlap = len(set(topic_terms) & set(reference_terms)) / len(topic_terms)
        full_overlap = (
            len(set(full_terms) & set(reference_terms)) / len(full_terms) if full_terms else 0.0
        )
        overlap = max(topic_overlap, full_overlap)
        title_similarity = topic_similarity(opportunity.topic, reference.text)
        differentiation = tuple(
            topic_terms[term] for term in topic_terms if term not in reference_terms
        )[:8]
        assessments.append((overlap, title_similarity, reference, differentiation))

    overlap, title_similarity, reference, differentiation = max(
        assessments,
        key=lambda item: (
            item[0] * 0.3 + item[1] * 0.7,
            item[0],
            item[2].reference_id,
        ),
    )
    local_reservation = reference.source in {"episode", "creator_backlog"}
    if (
        title_similarity >= 0.82
        or (overlap >= 0.75 and len(differentiation) <= 1)
        or (local_reservation and overlap >= 0.55)
    ):
        classification = "repeat"
    elif overlap >= 0.4:
        classification = "adjacent"
    else:
        classification = "new"
    return _CoverageAssessment(
        classification=classification,
        reference=reference,
        overlap=_unit(overlap),
        differentiation_terms=differentiation,
    )


def _coverage_terms(value: str) -> dict[str, str]:
    terms: dict[str, str] = {}
    for match in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", value):
        original = match.lower()
        normalized = _coverage_stem(original)
        if (
            len(normalized) < 3
            or original in _COVERAGE_STOP_WORDS
            or normalized in _COVERAGE_STOP_WORDS
        ):
            continue
        terms.setdefault(normalized, original)
    return terms


def _coverage_stem(value: str) -> str:
    aliases = {
        "businesses": "business",
        "costs": "cost",
        "deductions": "deduction",
        "fees": "fee",
        "markups": "markup",
        "movers": "move",
        "rates": "rate",
        "remittances": "remittance",
        "transfers": "transfer",
    }
    if value in aliases:
        return aliases[value]
    for suffix in ("ments", "ment", "ies", "ing", "ed", "es", "s"):
        if len(value) > len(suffix) + 3 and value.endswith(suffix):
            return value[: -len(suffix)] + ("y" if suffix == "ies" else "")
    return value


def _strongest_reference(
    text: str,
    references: tuple[TopicReference, ...],
) -> tuple[TopicReference | None, float]:
    if not references:
        return None, 0.0
    scored = tuple((item, topic_similarity(text, item.text)) for item in references)
    return max(scored, key=lambda pair: (pair[1], pair[0].reference_id))


def _rationale(
    scores: dict[str, float],
    *,
    unknown_factors: tuple[str, ...],
    penalties: dict[str, float],
    duplicate: TopicReference | None,
    duplicate_similarity: float | None,
    coverage: _CoverageAssessment | None,
) -> str:
    strongest = sorted(scores.items(), key=lambda item: (-item[1], item[0]))[:3]
    parts = [
        "Score: " + ", ".join(f"{key.replace('_', ' ')}={value:.2f}" for key, value in strongest)
        if strongest
        else "Score has no known positive factors"
    ]
    if unknown_factors:
        parts.append("unknown=" + ", ".join(key.replace("_", " ") for key in unknown_factors))
    nonzero_penalties = {key: value for key, value in penalties.items() if value > 0}
    if nonzero_penalties:
        parts.append(
            "penalties="
            + ", ".join(
                f"{key.replace('_', ' ')}={value:.2f}" for key, value in nonzero_penalties.items()
            )
        )
    if coverage is not None and coverage.classification in {"adjacent", "repeat"}:
        detail = (
            ", distinct terms=" + ", ".join(coverage.differentiation_terms)
            if coverage.differentiation_terms
            else ""
        )
        parts.append(
            f"own-channel coverage={coverage.classification} against "
            f"{coverage.reference.reference_id} ({coverage.overlap:.2f}){detail}"
        )
    if duplicate is not None:
        parts.append(f"duplicate of {duplicate.reference_id} ({(duplicate_similarity or 0):.2f})")
    return "; ".join(parts) + "."


def _opportunity_text(opportunity: TopicOpportunity) -> str:
    return " ".join(
        item
        for item in (
            opportunity.topic,
            opportunity.angle,
            opportunity.audience_question,
            opportunity.viewer_tension,
            opportunity.viewer_promise,
        )
        if item
    )


def _normalized_text(value: str) -> str:
    return " ".join(_tokens(value))


def _tokens(value: str) -> tuple[str, ...]:
    return tuple(
        token for token in re.findall(r"[a-z0-9]+", value.lower()) if token not in STOP_WORDS
    )


def _explicit_unit_value(value: Any) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    return _unit(float(value))


def _unit(value: float) -> float:
    return max(0.0, min(1.0, float(value)))
