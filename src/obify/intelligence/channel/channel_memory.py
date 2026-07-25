from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from obify.domain.channel_memory import (
    AudienceQuestion,
    PackagingPattern,
    RetentionLesson,
    TopicMapEntry,
)
from obify.domain.recommendations import NextVideoQueue
from obify.domain.youtube_intelligence import StrategyLesson
from obify.domain.channel_strategy import (
    ChannelStrategy,
    StrategyProvenance,
    TopicOpportunity,
)
from obify.intelligence.shared.io_safety import IntelligenceResourceLimitError, read_bounded_bytes
from obify.intelligence.channel.learning_store import (
    StrategyLessonStoreError,
    lesson_store_sha256,
    load_strategy_lessons,
)
from obify.intelligence.channel.memory_documents import (
    MemoryDocumentValidationError,
    load_memory_documents,
)
from obify.intelligence.strategy.recommendation_queue import (
    RecommendationQueueError,
    load_next_video_queue,
)
from obify.storage.channels import ChannelRef


SUPPORTED_SCHEMA_VERSION = 1
OPPORTUNITY_STATUSES = {
    "candidate",
    "shortlisted",
    "selected",
    "produced",
    "rejected",
}


class ChannelStrategyValidationError(ValueError):
    """Raised when an existing channel strategy file is malformed."""


@dataclass(frozen=True)
class ChannelMemory:
    """Validated channel strategy plus optional hand-authored opportunities."""

    strategy: ChannelStrategy
    opportunities: tuple[TopicOpportunity, ...]
    selected_opportunity_id: str | None
    provenance: StrategyProvenance
    topics: tuple[TopicMapEntry, ...] = ()
    packaging_patterns: tuple[PackagingPattern, ...] = ()
    retention_lessons: tuple[RetentionLesson, ...] = ()
    audience_questions: tuple[AudienceQuestion, ...] = ()
    strategy_lessons: tuple[StrategyLesson, ...] = ()
    source_provenance: tuple[StrategyProvenance, ...] = ()
    memory_version: str = ""
    recommendation_queue: NextVideoQueue | None = None


def load_channel_memory(
    channel: ChannelRef,
    *,
    strategy_path: str | Path | None = None,
) -> ChannelMemory | None:
    """Load optional channel memory; absence is a supported no-op."""

    path = channel.strategy_path(strategy_path)
    if not path.exists():
        return None
    try:
        source = read_bounded_bytes(path)
        raw = yaml.safe_load(source.decode("utf-8"))
    except (IntelligenceResourceLimitError, UnicodeError, yaml.YAMLError) as exc:
        raise ChannelStrategyValidationError(f"Could not read {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ChannelStrategyValidationError(f"{path} must contain a YAML mapping.")

    strategy = _parse_strategy(raw, channel=channel, path=path)
    opportunities = _parse_opportunities(raw.get("opportunities"), path=path)
    selected_opportunity_id = _optional_string(
        raw.get("selected_opportunity_id"),
        field_name="selected_opportunity_id",
        path=path,
    )
    selected_status_ids = tuple(
        item.opportunity_id for item in opportunities if item.status == "selected"
    )
    if selected_opportunity_id is None and len(selected_status_ids) == 1:
        selected_opportunity_id = selected_status_ids[0]
    if len(selected_status_ids) > 1 and selected_opportunity_id is None:
        raise ChannelStrategyValidationError(
            f"{path} marks multiple opportunities selected; set selected_opportunity_id."
        )
    if selected_opportunity_id is not None and selected_opportunity_id not in {
        item.opportunity_id for item in opportunities
    }:
        raise ChannelStrategyValidationError(
            f"{path} selects unknown opportunity {selected_opportunity_id!r}."
        )

    document_version = _document_version(raw, path=path)
    main_provenance = StrategyProvenance(
        source_path=channel.relative_path(path),
        source_sha256=hashlib.sha256(source).hexdigest(),
        schema_version=strategy.schema_version,
        document_version=document_version,
        channel_id=strategy.channel_id,
        item_count=len(opportunities),
    )
    try:
        documents = load_memory_documents(channel)
    except MemoryDocumentValidationError as exc:
        raise ChannelStrategyValidationError(str(exc)) from exc
    try:
        queue = load_next_video_queue(channel)
    except RecommendationQueueError as exc:
        raise ChannelStrategyValidationError(str(exc)) from exc
    try:
        lesson_collection = load_strategy_lessons(channel)
    except StrategyLessonStoreError as exc:
        raise ChannelStrategyValidationError(str(exc)) from exc
    lesson_provenance = (
        StrategyProvenance(
            source_path=channel.relative_path(channel.strategy_lessons_path),
            source_sha256=lesson_store_sha256(channel),
            schema_version=lesson_collection.schema_version,
            document_version=lesson_collection.document_version,
            channel_id=channel.channel_id,
            source_type="strategy_lessons_yaml",
            item_count=len(lesson_collection.lessons),
        )
        if lesson_collection is not None
        else None
    )
    combined_opportunities = _merge_queue_opportunities(opportunities, queue)
    if queue is not None and queue.selected_opportunity_id:
        selected_opportunity_id = queue.selected_opportunity_id
    sources = (
        main_provenance,
        *documents.provenance,
        *((lesson_provenance,) if lesson_provenance else ()),
    )
    memory_version = hashlib.sha256(
        "|".join(
            f"{item.source_path}:{item.document_version}:{item.source_sha256}" for item in sources
        ).encode("utf-8")
    ).hexdigest()
    return ChannelMemory(
        strategy=strategy,
        opportunities=combined_opportunities,
        selected_opportunity_id=selected_opportunity_id,
        provenance=main_provenance,
        topics=documents.topics,
        packaging_patterns=documents.packaging_patterns,
        retention_lessons=documents.retention_lessons,
        audience_questions=documents.audience_questions,
        strategy_lessons=lesson_collection.lessons if lesson_collection else (),
        source_provenance=sources,
        memory_version=memory_version,
        recommendation_queue=queue,
    )


def _parse_strategy(raw: dict[str, Any], *, channel: ChannelRef, path: Path) -> ChannelStrategy:
    schema_version = raw.get("schema_version", SUPPORTED_SCHEMA_VERSION)
    _document_version(raw, path=path)
    if not isinstance(schema_version, int) or isinstance(schema_version, bool):
        raise ChannelStrategyValidationError(f"{path}: schema_version must be an integer.")
    if schema_version != SUPPORTED_SCHEMA_VERSION:
        raise ChannelStrategyValidationError(
            f"{path}: unsupported schema_version {schema_version}; "
            f"expected {SUPPORTED_SCHEMA_VERSION}."
        )

    channel_promise = _string(raw.get("channel_promise"), "channel_promise", path)
    target_audience = _string(raw.get("target_audience"), "target_audience", path)
    content_pillars = _string_tuple(raw.get("content_pillars"), "content_pillars", path)
    if not channel_promise and not target_audience and not content_pillars:
        raise ChannelStrategyValidationError(
            f"{path} must define channel_promise, target_audience, or content_pillars."
        )

    return ChannelStrategy(
        schema_version=schema_version,
        channel_id=_optional_string(raw.get("channel_id"), "channel_id", path)
        or channel.channel_id,
        channel_promise=channel_promise,
        target_audience=target_audience,
        content_pillars=content_pillars,
        exclusions=_string_tuple(raw.get("exclusions"), "exclusions", path),
        preferred_formats=_string_tuple(raw.get("preferred_formats"), "preferred_formats", path),
        duration_bands_sec=_duration_bands(raw.get("duration_bands_sec"), path=path),
        voice_principles=_string_tuple(raw.get("voice_principles"), "voice_principles", path),
        evidence_principles=_string_tuple(
            raw.get("evidence_principles"), "evidence_principles", path
        ),
        visual_principles=_string_tuple(raw.get("visual_principles"), "visual_principles", path),
        packaging_principles=_string_tuple(
            raw.get("packaging_principles"), "packaging_principles", path
        ),
        retention_principles=_string_tuple(
            raw.get("retention_principles"), "retention_principles", path
        ),
        goals=_string_tuple(raw.get("goals"), "goals", path),
        priorities=_string_tuple(raw.get("priorities"), "priorities", path),
        metadata=_mapping(raw.get("metadata"), "metadata", path),
    )


def _parse_opportunities(value: Any, *, path: Path) -> tuple[TopicOpportunity, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ChannelStrategyValidationError(f"{path}: opportunities must be a list.")
    opportunities: list[TopicOpportunity] = []
    seen_ids: set[str] = set()
    for index, raw in enumerate(value):
        field = f"opportunities[{index}]"
        if not isinstance(raw, dict):
            raise ChannelStrategyValidationError(f"{path}: {field} must be a mapping.")
        opportunity_id = _required_string(
            raw.get("opportunity_id") or raw.get("id"),
            f"{field}.opportunity_id",
            path,
        )
        if opportunity_id in seen_ids:
            raise ChannelStrategyValidationError(
                f"{path}: duplicate opportunity_id {opportunity_id!r}."
            )
        seen_ids.add(opportunity_id)
        status = _string(raw.get("status"), f"{field}.status", path) or "candidate"
        if status not in OPPORTUNITY_STATUSES:
            raise ChannelStrategyValidationError(
                f"{path}: {field}.status must be one of {sorted(OPPORTUNITY_STATUSES)}."
            )
        confidence = _optional_number(raw.get("confidence"), f"{field}.confidence", path)
        if confidence is not None and not 0 <= confidence <= 1:
            raise ChannelStrategyValidationError(
                f"{path}: {field}.confidence must be between 0 and 1."
            )
        opportunities.append(
            TopicOpportunity(
                opportunity_id=opportunity_id,
                topic=_required_string(raw.get("topic"), f"{field}.topic", path),
                angle=_string(raw.get("angle"), f"{field}.angle", path),
                audience_question=_string(
                    raw.get("audience_question"), f"{field}.audience_question", path
                ),
                target_viewer=_string(raw.get("target_viewer"), f"{field}.target_viewer", path),
                viewer_tension=_string(raw.get("viewer_tension"), f"{field}.viewer_tension", path),
                viewer_promise=_string(raw.get("viewer_promise"), f"{field}.viewer_promise", path),
                click_trigger=_string(raw.get("click_trigger"), f"{field}.click_trigger", path),
                payoff=_string(raw.get("payoff"), f"{field}.payoff", path),
                title_directions=_string_tuple(
                    raw.get("title_directions"), f"{field}.title_directions", path
                ),
                thumbnail_concept=_string(
                    raw.get("thumbnail_concept"), f"{field}.thumbnail_concept", path
                ),
                title_thumbnail_relationship=_string(
                    raw.get("title_thumbnail_relationship"),
                    f"{field}.title_thumbnail_relationship",
                    path,
                ),
                opening_contract=_string(
                    raw.get("opening_contract"), f"{field}.opening_contract", path
                ),
                retention_spine=_string_tuple(
                    raw.get("retention_spine"), f"{field}.retention_spine", path
                ),
                must_cover_evidence=_string_tuple(
                    raw.get("must_cover_evidence"), f"{field}.must_cover_evidence", path
                ),
                visual_proof_opportunities=_string_tuple(
                    raw.get("visual_proof_opportunities"),
                    f"{field}.visual_proof_opportunities",
                    path,
                ),
                risks=_string_tuple(raw.get("risks"), f"{field}.risks", path),
                constraints=_string_tuple(raw.get("constraints"), f"{field}.constraints", path),
                applicable_lessons=_string_tuple(
                    raw.get("applicable_lessons"), f"{field}.applicable_lessons", path
                ),
                evidence_ids=_string_tuple(raw.get("evidence_ids"), f"{field}.evidence_ids", path),
                scores=_scores(raw.get("scores"), field_name=f"{field}.scores", path=path),
                rationale=_string(raw.get("rationale"), f"{field}.rationale", path),
                confidence=confidence,
                status=status,  # type: ignore[arg-type]
                metadata=_mapping(raw.get("metadata"), f"{field}.metadata", path),
            )
        )
    return tuple(opportunities)


def _duration_bands(value: Any, *, path: Path) -> tuple[tuple[int, int], ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ChannelStrategyValidationError(f"{path}: duration_bands_sec must be a list.")
    bands: list[tuple[int, int]] = []
    for index, item in enumerate(value):
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise ChannelStrategyValidationError(
                f"{path}: duration_bands_sec[{index}] must contain [minimum, maximum]."
            )
        minimum, maximum = item
        if (
            not isinstance(minimum, int)
            or isinstance(minimum, bool)
            or not isinstance(maximum, int)
            or isinstance(maximum, bool)
            or minimum < 1
            or maximum < minimum
        ):
            raise ChannelStrategyValidationError(
                f"{path}: duration_bands_sec[{index}] must be positive and ordered."
            )
        bands.append((minimum, maximum))
    return tuple(bands)


def _scores(value: Any, *, field_name: str, path: Path) -> dict[str, float]:
    mapping = _mapping(value, field_name, path)
    scores: dict[str, float] = {}
    for key, raw_score in mapping.items():
        if not isinstance(key, str) or not key.strip():
            raise ChannelStrategyValidationError(f"{path}: {field_name} keys must be text.")
        score = _optional_number(raw_score, f"{field_name}.{key}", path)
        assert score is not None
        if not 0 <= score <= 1:
            raise ChannelStrategyValidationError(
                f"{path}: {field_name}.{key} must be between 0 and 1."
            )
        scores[key.strip()] = score
    return scores


def _mapping(value: Any, field_name: str, path: Path) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ChannelStrategyValidationError(f"{path}: {field_name} must be a mapping.")
    return dict(value)


def _string_tuple(value: Any, field_name: str, path: Path) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ChannelStrategyValidationError(f"{path}: {field_name} must be a list.")
    result: list[str] = []
    for index, item in enumerate(value):
        if isinstance(item, dict):
            raise ChannelStrategyValidationError(
                f"{path}: {field_name}[{index}] must be text. "
                "Quote YAML list values that contain a colon followed by a space."
            )
        text = _string(item, f"{field_name}[{index}]", path)
        if text:
            result.append(text)
    return tuple(result)


def _required_string(value: Any, field_name: str, path: Path) -> str:
    text = _string(value, field_name, path)
    if not text:
        raise ChannelStrategyValidationError(f"{path}: {field_name} is required.")
    return text


def _optional_string(value: Any, field_name: str, path: Path) -> str | None:
    text = _string(value, field_name, path)
    return text or None


def _string(value: Any, field_name: str, path: Path) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ChannelStrategyValidationError(f"{path}: {field_name} must be text.")
    return value.strip()


def _optional_number(value: Any, field_name: str, path: Path) -> float | None:
    if value is None:
        return None
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ChannelStrategyValidationError(f"{path}: {field_name} must be a number.")
    return float(value)


def _document_version(raw: dict[str, Any], *, path: Path) -> int:
    version = raw.get("document_version", 1)
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ChannelStrategyValidationError(
            f"{path}: document_version must be a positive integer."
        )
    return version


def _merge_queue_opportunities(
    manual: tuple[TopicOpportunity, ...],
    queue: NextVideoQueue | None,
) -> tuple[TopicOpportunity, ...]:
    if queue is None:
        return manual
    merged = {item.opportunity_id: item for item in manual}
    merged.update({item.opportunity_id: item for item in queue.opportunities})
    return tuple(merged[key] for key in sorted(merged))
