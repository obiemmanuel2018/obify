from __future__ import annotations

from dataclasses import asdict
from datetime import date, datetime, timezone
from typing import Any, Iterable

from obify.domain import (
    StrategyFreshness,
    StrategyProvenanceEntry,
    StrategyQualityDimension,
    StrategyQualityFinding,
    StrategyQualityReport,
    TopicOpportunity,
)
from obify.intelligence.channel.channel_memory import ChannelMemory
from obify.intelligence.strategy.opportunity_scoring import topic_similarity


QUALITY_DIMENSIONS: tuple[StrategyQualityDimension, ...] = (
    "evidence_coverage",
    "freshness",
    "confidence",
    "duplication",
    "contradiction",
    "overfitting",
)
DATE_KEYS = ("observed_at", "updated_at", "reviewed_at", "captured_at", "created_at")
EXPIRY_KEYS = ("expires_at", "expiry_at", "valid_until")


def build_strategy_quality_report(
    memory: ChannelMemory,
    *,
    opportunity: TopicOpportunity | None = None,
    reference_date: date | None = None,
    stale_after_days: int = 180,
    duplicate_threshold: float = 0.82,
) -> StrategyQualityReport:
    """Review channel strategy without mutating or selecting any strategy."""

    today = reference_date or datetime.now(timezone.utc).date()
    findings: list[StrategyQualityFinding] = []
    provenance = _provenance(memory, opportunity, today=today, stale_after_days=stale_after_days)
    _check_evidence(memory, opportunity, findings)
    _check_freshness(memory, opportunity, findings, today=today, stale_after_days=stale_after_days)
    _check_confidence(memory, opportunity, findings)
    _check_duplicates(
        memory,
        opportunity,
        findings,
        duplicate_threshold=duplicate_threshold,
    )
    _check_contradictions(memory, opportunity, findings, duplicate_threshold=duplicate_threshold)
    _check_overfitting(memory, opportunity, findings)
    findings.sort(
        key=lambda item: (QUALITY_DIMENSIONS.index(item.dimension), item.code, item.subject_id)
    )
    checks = {
        dimension: not any(
            item.dimension == dimension and item.severity == "warning" for item in findings
        )
        for dimension in QUALITY_DIMENSIONS
    }
    return StrategyQualityReport(
        channel_id=memory.strategy.channel_id or "",
        opportunity_id=opportunity.opportunity_id if opportunity else None,
        status="ready" if all(checks.values()) else "advisory",
        checks=checks,
        findings=tuple(findings),
        provenance=provenance,
        memory_version=memory.memory_version,
        evaluated_at=today.isoformat(),
        metadata={
            "stale_after_days": stale_after_days,
            "duplicate_threshold": duplicate_threshold,
            "source_count": len(memory.source_provenance),
        },
    )


def strategy_quality_payload(report: StrategyQualityReport) -> dict[str, Any]:
    payload = asdict(report)
    payload["counts"] = {
        "findings": len(report.findings),
        "warnings": sum(item.severity == "warning" for item in report.findings),
        "provenance": len(report.provenance),
        "fact": sum(item.classification == "fact" for item in report.provenance),
        "inference": sum(item.classification == "inference" for item in report.provenance),
        "creative_judgment": sum(
            item.classification == "creative_judgment" for item in report.provenance
        ),
        "missing_evidence": sum(
            item.classification == "missing_evidence" for item in report.provenance
        ),
    }
    return payload


def _check_evidence(
    memory: ChannelMemory,
    opportunity: TopicOpportunity | None,
    findings: list[StrategyQualityFinding],
) -> None:
    for kind, item_id, statement, evidence_ids, source_path in _reviewed_memory_items(memory):
        if evidence_ids:
            continue
        _add(
            findings,
            code=f"{kind}_evidence_missing",
            dimension="evidence_coverage",
            message=f"Accepted {kind.replace('_', ' ')} {item_id!r} has no evidence reference.",
            recommendation="Attach one or more evidence_ids or return the item to candidate status.",
            subject_id=item_id,
            source_path=source_path,
        )
    if opportunity is None:
        return
    if opportunity.must_cover_evidence and not opportunity.evidence_ids:
        _add(
            findings,
            code="opportunity_evidence_unbound",
            dimension="evidence_coverage",
            message=(
                f"Opportunity {opportunity.opportunity_id!r} requires evidence but references no "
                "evidence IDs."
            ),
            recommendation="Bind the required claims to evidence_ids before production.",
            subject_id=opportunity.opportunity_id,
            source_path=_opportunity_source(memory, opportunity),
        )


def _check_freshness(
    memory: ChannelMemory,
    opportunity: TopicOpportunity | None,
    findings: list[StrategyQualityFinding],
    *,
    today: date,
    stale_after_days: int,
) -> None:
    values = [
        (kind, item_id, metadata, source_path)
        for kind, item_id, _statement, _evidence, source_path, metadata in _reviewed_memory_items(
            memory, include_metadata=True
        )
    ]
    if opportunity is not None:
        values.append(
            (
                "opportunity",
                opportunity.opportunity_id,
                opportunity.metadata,
                _opportunity_source(memory, opportunity),
            )
        )
    for kind, item_id, metadata, source_path in values:
        freshness, observed_at = _freshness(
            metadata, today=today, stale_after_days=stale_after_days
        )
        if freshness == "current":
            continue
        messages = {
            "unknown": f"{kind.replace('_', ' ').title()} {item_id!r} has no review or observation date.",
            "stale": f"{kind.replace('_', ' ').title()} {item_id!r} is based on stale evidence ({observed_at}).",
            "expired": f"{kind.replace('_', ' ').title()} {item_id!r} has expired evidence ({observed_at}).",
            "invalid": f"{kind.replace('_', ' ').title()} {item_id!r} contains an invalid evidence date.",
        }
        _add(
            findings,
            code=f"{kind}_freshness_{freshness}",
            dimension="freshness",
            message=messages[freshness],
            recommendation="Record reviewed_at/observed_at and valid_until where evidence can age.",
            subject_id=item_id,
            source_path=source_path,
        )


def _check_confidence(
    memory: ChannelMemory,
    opportunity: TopicOpportunity | None,
    findings: list[StrategyQualityFinding],
) -> None:
    for kind, item_id, _statement, _evidence, source_path, confidence in _confidence_items(memory):
        if confidence is None:
            _add(
                findings,
                code=f"{kind}_confidence_unknown",
                dimension="confidence",
                message=f"Accepted {kind.replace('_', ' ')} {item_id!r} has unknown confidence.",
                recommendation="Record confidence or return the item to candidate status.",
                subject_id=item_id,
                source_path=source_path,
            )
        elif confidence < 0.5:
            _add(
                findings,
                code=f"{kind}_confidence_low",
                dimension="confidence",
                message=f"Accepted {kind.replace('_', ' ')} {item_id!r} has low confidence ({confidence:.2f}).",
                recommendation="Gather more evidence or treat this as an experiment.",
                subject_id=item_id,
                source_path=source_path,
            )
    if opportunity is None:
        return
    if opportunity.confidence is None:
        _add(
            findings,
            code="opportunity_confidence_unknown",
            dimension="confidence",
            message=f"Opportunity {opportunity.opportunity_id!r} has unknown recommendation confidence.",
            recommendation="Score the opportunity or label it as an exploration.",
            subject_id=opportunity.opportunity_id,
            source_path=_opportunity_source(memory, opportunity),
        )
    elif opportunity.confidence < 0.5:
        _add(
            findings,
            code="opportunity_confidence_low",
            dimension="confidence",
            message=f"Opportunity {opportunity.opportunity_id!r} has low confidence ({opportunity.confidence:.2f}).",
            recommendation="Treat the video as an explicit exploration and reduce unsupported certainty.",
            subject_id=opportunity.opportunity_id,
            source_path=_opportunity_source(memory, opportunity),
        )
    scorecard = opportunity.metadata.get("scorecard")
    unknown = scorecard.get("unknown_factors") if isinstance(scorecard, dict) else None
    if isinstance(unknown, (list, tuple)) and unknown:
        _add(
            findings,
            code="opportunity_score_factors_unknown",
            dimension="confidence",
            message="Opportunity score has unknown factors: " + ", ".join(map(str, unknown)) + ".",
            recommendation="Keep unknown factors visible; add evidence only where it can be supported.",
            subject_id=opportunity.opportunity_id,
            source_path=_opportunity_source(memory, opportunity),
        )


def _check_duplicates(
    memory: ChannelMemory,
    opportunity: TopicOpportunity | None,
    findings: list[StrategyQualityFinding],
    *,
    duplicate_threshold: float,
) -> None:
    candidates = (
        (opportunity,)
        if opportunity is not None
        else tuple(
            item for item in memory.opportunities if item.status not in {"rejected", "produced"}
        )
    )
    for candidate in candidates:
        candidate_text = _opportunity_text(candidate)
        for other in memory.opportunities:
            if other.opportunity_id == candidate.opportunity_id or other.status == "rejected":
                continue
            similarity = topic_similarity(candidate_text, _opportunity_text(other))
            if similarity < duplicate_threshold:
                continue
            pair_id = "|".join(sorted((candidate.opportunity_id, other.opportunity_id)))
            if any(item.subject_id == pair_id for item in findings):
                continue
            _add(
                findings,
                code="opportunity_duplicate",
                dimension="duplication",
                message=(
                    f"Opportunities {candidate.opportunity_id!r} and {other.opportunity_id!r} "
                    f"are {similarity:.0%} similar."
                ),
                recommendation="Differentiate the audience question, mechanism, or payoff before selection.",
                subject_id=pair_id,
                source_path=_opportunity_source(memory, candidate),
            )


def _check_contradictions(
    memory: ChannelMemory,
    opportunity: TopicOpportunity | None,
    findings: list[StrategyQualityFinding],
    *,
    duplicate_threshold: float,
) -> None:
    if opportunity is None:
        return
    candidate_text = _opportunity_text(opportunity)
    conflicts = [
        (f"topic:{item.topic_id}", item.topic) for item in memory.topics if item.status == "avoid"
    ]
    conflicts.extend(("strategy:exclusion", value) for value in memory.strategy.exclusions)
    for conflict_id, text in conflicts:
        similarity = max(
            topic_similarity(candidate_text, text),
            topic_similarity(opportunity.topic, text),
        )
        if similarity < duplicate_threshold:
            continue
        _add(
            findings,
            code="opportunity_strategy_contradiction",
            dimension="contradiction",
            message=(
                f"Opportunity {opportunity.opportunity_id!r} overlaps excluded direction "
                f"{text!r} ({similarity:.0%})."
            ),
            recommendation="Clarify the differentiating angle or choose a strategy-aligned topic.",
            subject_id=f"{opportunity.opportunity_id}|{conflict_id}",
            source_path=_opportunity_source(memory, opportunity),
        )


def _check_overfitting(
    memory: ChannelMemory,
    opportunity: TopicOpportunity | None,
    findings: list[StrategyQualityFinding],
) -> None:
    for kind, item_id, _statement, evidence_ids, source_path, confidence, metadata in _lesson_items(
        memory
    ):
        sample_size = metadata.get("sample_size")
        small_sample = (
            isinstance(sample_size, int) and not isinstance(sample_size, bool) and sample_size < 2
        )
        if (confidence or 0) >= 0.75 and (len(evidence_ids) < 2 or small_sample):
            _add(
                findings,
                code=f"{kind}_single_example_overfit",
                dimension="overfitting",
                message=(
                    f"Accepted {kind.replace('_', ' ')} {item_id!r} has high confidence but "
                    "fewer than two supporting observations."
                ),
                recommendation="Keep it narrow or confirm it across another relevant video before generalizing.",
                subject_id=item_id,
                source_path=source_path,
                evidence_ids=evidence_ids,
            )
    if (
        opportunity is not None
        and (opportunity.confidence or 0) >= 0.8
        and not opportunity.evidence_ids
    ):
        _add(
            findings,
            code="opportunity_unsupported_high_confidence",
            dimension="overfitting",
            message=f"Opportunity {opportunity.opportunity_id!r} is high-confidence without evidence references.",
            recommendation="Lower confidence or bind the recommendation to supporting evidence.",
            subject_id=opportunity.opportunity_id,
            source_path=_opportunity_source(memory, opportunity),
        )


def _provenance(
    memory: ChannelMemory,
    opportunity: TopicOpportunity | None,
    *,
    today: date,
    stale_after_days: int,
) -> tuple[StrategyProvenanceEntry, ...]:
    main = memory.provenance
    entries = [
        StrategyProvenanceEntry(
            path="channel_strategy",
            classification="creative_judgment",
            summary="Channel promise, audience, pillars, principles, and exclusions.",
            source_path=main.source_path,
            source_sha256=main.source_sha256,
            freshness=_freshness(
                memory.strategy.metadata, today=today, stale_after_days=stale_after_days
            )[0],
            observed_at=_freshness(
                memory.strategy.metadata, today=today, stale_after_days=stale_after_days
            )[1],
        )
    ]
    for kind, item_id, statement, evidence_ids, source_path, metadata in _reviewed_memory_items(
        memory, include_metadata=True
    ):
        source = _source(memory, source_path)
        freshness, observed_at = _freshness(
            metadata, today=today, stale_after_days=stale_after_days
        )
        entries.append(
            StrategyProvenanceEntry(
                path=f"{kind}.{item_id}",
                classification="inference" if evidence_ids else "missing_evidence",
                summary=statement,
                source_path=source_path,
                source_sha256=source.source_sha256 if source else "",
                evidence_ids=evidence_ids,
                confidence=getattr(_memory_item(memory, kind, item_id), "confidence", None),
                freshness=freshness,
                observed_at=observed_at,
            )
        )
    if opportunity is not None:
        source_path = _opportunity_source(memory, opportunity)
        source = _source(memory, source_path)
        freshness, observed_at = _freshness(
            opportunity.metadata, today=today, stale_after_days=stale_after_days
        )
        entries.extend(
            (
                StrategyProvenanceEntry(
                    path=f"opportunities.{opportunity.opportunity_id}.recommendation",
                    classification="inference",
                    summary=opportunity.rationale
                    or "Recommendation score and reason to make the video.",
                    source_path=source_path,
                    source_sha256=source.source_sha256 if source else "",
                    evidence_ids=opportunity.evidence_ids,
                    confidence=opportunity.confidence,
                    freshness=freshness,
                    observed_at=observed_at,
                ),
                StrategyProvenanceEntry(
                    path=f"opportunities.{opportunity.opportunity_id}.creative_contract",
                    classification="creative_judgment",
                    summary="Viewer promise, title/thumbnail direction, opening, retention spine, and payoff.",
                    source_path=source_path,
                    source_sha256=source.source_sha256 if source else "",
                    freshness=freshness,
                    observed_at=observed_at,
                ),
                StrategyProvenanceEntry(
                    path=f"opportunities.{opportunity.opportunity_id}.evidence",
                    classification="fact" if opportunity.evidence_ids else "missing_evidence",
                    summary=(
                        "Evidence references and required proof boundary."
                        if opportunity.evidence_ids
                        else "No evidence references are bound to this opportunity."
                    ),
                    source_path=source_path,
                    source_sha256=source.source_sha256 if source else "",
                    evidence_ids=opportunity.evidence_ids,
                    freshness=freshness,
                    observed_at=observed_at,
                ),
            )
        )
    return tuple(entries)


def _reviewed_memory_items(memory: ChannelMemory, *, include_metadata: bool = False):
    source_paths = {
        "packaging_pattern": _source_path(memory, "packaging_patterns_yaml"),
        "retention_lesson": _source_path(memory, "retention_lessons_yaml"),
        "audience_question": _source_path(memory, "audience_questions_yaml"),
        "strategy_lesson": _source_path(memory, "strategy_lessons_yaml"),
    }
    values = [
        (
            "packaging_pattern",
            item.pattern_id,
            item.statement,
            item.evidence_ids,
            source_paths["packaging_pattern"],
            item.metadata,
        )
        for item in memory.packaging_patterns
        if item.status == "accepted"
    ]
    values.extend(
        (
            "retention_lesson",
            item.lesson_id,
            item.statement,
            item.evidence_ids,
            source_paths["retention_lesson"],
            item.metadata,
        )
        for item in memory.retention_lessons
        if item.status == "accepted"
    )
    values.extend(
        (
            "audience_question",
            item.question_id,
            item.question,
            item.evidence_ids,
            source_paths["audience_question"],
            item.metadata,
        )
        for item in memory.audience_questions
        if item.status == "accepted"
    )
    values.extend(
        (
            "strategy_lesson",
            item.lesson_id,
            item.statement,
            item.evidence_ids,
            source_paths["strategy_lesson"],
            {
                **item.metadata,
                "reviewed_at": item.reviewed_at,
                "created_at": item.created_at,
                "expires_at": item.expires_at,
                "sample_size": item.sample_size,
            },
        )
        for item in memory.strategy_lessons
        if item.status == "accepted"
    )
    if include_metadata:
        return tuple(values)
    return tuple(value[:-1] for value in values)


def _confidence_items(memory: ChannelMemory):
    values = []
    for kind, item_id, statement, evidence_ids, source_path in _reviewed_memory_items(memory):
        item = _memory_item(memory, kind, item_id)
        if hasattr(item, "confidence"):
            values.append((kind, item_id, statement, evidence_ids, source_path, item.confidence))
    return tuple(values)


def _lesson_items(memory: ChannelMemory):
    values = []
    for kind, item_id, statement, evidence_ids, source_path, metadata in _reviewed_memory_items(
        memory, include_metadata=True
    ):
        item = _memory_item(memory, kind, item_id)
        if kind != "audience_question":
            values.append(
                (kind, item_id, statement, evidence_ids, source_path, item.confidence, metadata)
            )
    return tuple(values)


def _memory_item(memory: ChannelMemory, kind: str, item_id: str):
    collections = {
        "packaging_pattern": (memory.packaging_patterns, "pattern_id"),
        "retention_lesson": (memory.retention_lessons, "lesson_id"),
        "audience_question": (memory.audience_questions, "question_id"),
        "strategy_lesson": (memory.strategy_lessons, "lesson_id"),
    }
    items, key = collections[kind]
    return next(item for item in items if getattr(item, key) == item_id)


def _freshness(
    metadata: dict[str, Any],
    *,
    today: date,
    stale_after_days: int,
) -> tuple[StrategyFreshness, str | None]:
    expiry_value = next((metadata.get(key) for key in EXPIRY_KEYS if metadata.get(key)), None)
    if expiry_value is not None:
        expiry = _parse_date(expiry_value)
        if expiry is None:
            return "invalid", str(expiry_value)
        if expiry < today:
            return "expired", expiry.isoformat()
    observed_value = next((metadata.get(key) for key in DATE_KEYS if metadata.get(key)), None)
    if observed_value is None:
        return "unknown", None
    observed = _parse_date(observed_value)
    if observed is None:
        return "invalid", str(observed_value)
    if (today - observed).days > stale_after_days:
        return "stale", observed.isoformat()
    return "current", observed.isoformat()


def _parse_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None


def _source_path(memory: ChannelMemory, source_type: str) -> str:
    source = next(
        (item for item in memory.source_provenance if item.source_type == source_type), None
    )
    return source.source_path if source else memory.provenance.source_path


def _opportunity_source(memory: ChannelMemory, opportunity: TopicOpportunity) -> str:
    candidate_source = opportunity.metadata.get("candidate_source")
    if memory.recommendation_queue is not None and candidate_source:
        return "strategy/next-video-queue.yaml"
    return memory.provenance.source_path


def _source(memory: ChannelMemory, source_path: str):
    return next(
        (item for item in memory.source_provenance if item.source_path == source_path), None
    )


def _opportunity_text(opportunity: TopicOpportunity) -> str:
    return " ".join(
        value
        for value in (
            opportunity.topic,
            opportunity.angle,
            opportunity.audience_question,
            opportunity.viewer_tension,
            opportunity.viewer_promise,
        )
        if value
    )


def _add(
    findings: list[StrategyQualityFinding],
    *,
    code: str,
    dimension: StrategyQualityDimension,
    message: str,
    recommendation: str,
    subject_id: str,
    source_path: str,
    evidence_ids: Iterable[str] = (),
) -> None:
    findings.append(
        StrategyQualityFinding(
            code=code,
            dimension=dimension,
            severity="warning",
            message=message,
            recommendation=recommendation,
            subject_id=subject_id,
            source_path=source_path,
            evidence_ids=tuple(evidence_ids),
        )
    )
