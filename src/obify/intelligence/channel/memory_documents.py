from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

import yaml

from obify.domain.channel_memory import (
    AudienceQuestion,
    MemoryItemStatus,
    PackagingPattern,
    RetentionLesson,
    TopicMapEntry,
    TopicMapStatus,
)
from obify.domain.channel_strategy import StrategyProvenance
from obify.intelligence.shared.io_safety import IntelligenceResourceLimitError, read_bounded_bytes
from obify.storage.channels import ChannelRef


MemoryDocumentName = Literal[
    "topic_map",
    "packaging_patterns",
    "retention_lessons",
    "audience_questions",
]

SUPPORTED_SCHEMA_VERSION = 1
MEMORY_ITEM_STATUSES = {"candidate", "accepted", "rejected", "superseded"}
TOPIC_MAP_STATUSES = {"active", "experimental", "avoid", "retired"}


class MemoryDocumentValidationError(ValueError):
    """Raised when a manual channel-memory document is malformed."""


class MemoryVersionConflictError(ValueError):
    """Raised when a write targets a stale manual-memory version."""


@dataclass(frozen=True)
class LoadedMemoryDocuments:
    topics: tuple[TopicMapEntry, ...] = ()
    packaging_patterns: tuple[PackagingPattern, ...] = ()
    retention_lessons: tuple[RetentionLesson, ...] = ()
    audience_questions: tuple[AudienceQuestion, ...] = ()
    provenance: tuple[StrategyProvenance, ...] = ()


DOCUMENT_PATHS: dict[MemoryDocumentName, str] = {
    "topic_map": "topic-map.yaml",
    "packaging_patterns": "packaging-patterns.yaml",
    "retention_lessons": "retention-lessons.yaml",
    "audience_questions": "audience-questions.yaml",
}


def load_memory_documents(channel: ChannelRef) -> LoadedMemoryDocuments:
    """Load every optional manual-memory document for one channel."""

    topics, topic_source = _load_document(channel, "topic_map", _parse_topics)
    packaging, packaging_source = _load_document(
        channel,
        "packaging_patterns",
        _parse_packaging_patterns,
    )
    retention, retention_source = _load_document(
        channel,
        "retention_lessons",
        _parse_retention_lessons,
    )
    questions, question_source = _load_document(
        channel,
        "audience_questions",
        _parse_audience_questions,
    )
    return LoadedMemoryDocuments(
        topics=cast(tuple[TopicMapEntry, ...], topics),
        packaging_patterns=cast(tuple[PackagingPattern, ...], packaging),
        retention_lessons=cast(tuple[RetentionLesson, ...], retention),
        audience_questions=cast(tuple[AudienceQuestion, ...], questions),
        provenance=tuple(
            source
            for source in (
                topic_source,
                packaging_source,
                retention_source,
                question_source,
            )
            if source is not None
        ),
    )


def write_channel_memory_document(
    channel: ChannelRef,
    document: MemoryDocumentName,
    payload: dict[str, Any],
    *,
    expected_version: int | None = None,
) -> Path:
    """Validate and atomically write a versioned manual-memory document."""

    path = _document_path(channel, document)
    current_source = read_bounded_bytes(path) if path.exists() else None
    current_raw = _decode_mapping(current_source, path) if current_source is not None else None
    current_version = _document_version(current_raw or {}, path=path) if current_raw else 0
    if expected_version is not None and expected_version != current_version:
        raise MemoryVersionConflictError(
            f"{path} is version {current_version}, not expected version {expected_version}."
        )

    candidate = dict(payload)
    candidate["schema_version"] = SUPPORTED_SCHEMA_VERSION
    candidate["document_version"] = current_version + 1
    _validate_document(document, candidate, path=path)
    encoded = yaml.safe_dump(candidate, sort_keys=False, allow_unicode=True).encode("utf-8")

    path.parent.mkdir(parents=True, exist_ok=True)
    if current_source is not None:
        history_dir = channel.strategy_dir / "history"
        history_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(current_source).hexdigest()[:12]
        history_path = history_dir / f"{path.stem}.v{current_version}.{digest}.yaml"
        if not history_path.exists():
            history_path.write_bytes(current_source)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(encoded)
    temporary.replace(path)
    return path


def _load_document(channel: ChannelRef, document: MemoryDocumentName, parser):
    path = _document_path(channel, document)
    if not path.exists():
        return (), None
    try:
        source = read_bounded_bytes(path)
        raw = _decode_mapping(source, path)
        items = parser(raw, path=path)
        version = _document_version(raw, path=path)
    except (IntelligenceResourceLimitError, UnicodeError, yaml.YAMLError) as exc:
        raise MemoryDocumentValidationError(f"Could not read {path}: {exc}") from exc
    return items, StrategyProvenance(
        source_path=channel.relative_path(path),
        source_sha256=hashlib.sha256(source).hexdigest(),
        schema_version=SUPPORTED_SCHEMA_VERSION,
        document_version=version,
        channel_id=channel.channel_id,
        source_type=f"{document}_yaml",
        item_count=len(items),
    )


def _document_path(channel: ChannelRef, document: MemoryDocumentName) -> Path:
    try:
        filename = DOCUMENT_PATHS[document]
    except KeyError as exc:
        raise MemoryDocumentValidationError(f"Unsupported memory document {document!r}.") from exc
    return channel.strategy_dir / filename


def _validate_document(
    document: MemoryDocumentName,
    raw: dict[str, Any],
    *,
    path: Path,
) -> None:
    parsers = {
        "topic_map": _parse_topics,
        "packaging_patterns": _parse_packaging_patterns,
        "retention_lessons": _parse_retention_lessons,
        "audience_questions": _parse_audience_questions,
    }
    parsers[document](raw, path=path)
    _document_version(raw, path=path)


def _parse_topics(raw: dict[str, Any], *, path: Path) -> tuple[TopicMapEntry, ...]:
    _document_header(raw, path=path)
    items = _item_mappings(raw.get("topics"), "topics", path)
    parsed: list[TopicMapEntry] = []
    seen: set[str] = set()
    for index, item in enumerate(items):
        field = f"topics[{index}]"
        topic_id = _unique_id(item, "topic_id", field, path, seen)
        status = _status(
            item.get("status"),
            field=f"{field}.status",
            path=path,
            allowed=TOPIC_MAP_STATUSES,
            default="active",
        )
        parsed.append(
            TopicMapEntry(
                topic_id=topic_id,
                topic=_required_text(item.get("topic"), f"{field}.topic", path),
                pillar=_text(item.get("pillar"), f"{field}.pillar", path),
                audience_need=_text(item.get("audience_need"), f"{field}.audience_need", path),
                angles=_text_tuple(item.get("angles"), f"{field}.angles", path),
                priority=_unit_number(item.get("priority"), f"{field}.priority", path),
                status=cast(TopicMapStatus, status),
                metadata=_mapping(item.get("metadata"), f"{field}.metadata", path),
            )
        )
    return tuple(parsed)


def _parse_packaging_patterns(
    raw: dict[str, Any],
    *,
    path: Path,
) -> tuple[PackagingPattern, ...]:
    _document_header(raw, path=path)
    items = _item_mappings(raw.get("patterns"), "patterns", path)
    parsed: list[PackagingPattern] = []
    seen: set[str] = set()
    for index, item in enumerate(items):
        field = f"patterns[{index}]"
        status = _memory_status(item.get("status"), field=field, path=path)
        parsed.append(
            PackagingPattern(
                pattern_id=_unique_id(item, "pattern_id", field, path, seen),
                statement=_required_text(item.get("statement"), f"{field}.statement", path),
                use_when=_text(item.get("use_when"), f"{field}.use_when", path),
                avoid_when=_text(item.get("avoid_when"), f"{field}.avoid_when", path),
                examples=_text_tuple(item.get("examples"), f"{field}.examples", path),
                confidence=_unit_number(item.get("confidence"), f"{field}.confidence", path),
                evidence_ids=_text_tuple(item.get("evidence_ids"), f"{field}.evidence_ids", path),
                status=status,
                metadata=_mapping(item.get("metadata"), f"{field}.metadata", path),
            )
        )
    return tuple(parsed)


def _parse_retention_lessons(
    raw: dict[str, Any],
    *,
    path: Path,
) -> tuple[RetentionLesson, ...]:
    _document_header(raw, path=path)
    items = _item_mappings(raw.get("lessons"), "lessons", path)
    parsed: list[RetentionLesson] = []
    seen: set[str] = set()
    for index, item in enumerate(items):
        field = f"lessons[{index}]"
        parsed.append(
            RetentionLesson(
                lesson_id=_unique_id(item, "lesson_id", field, path, seen),
                statement=_required_text(item.get("statement"), f"{field}.statement", path),
                recommended_action=_text(
                    item.get("recommended_action"),
                    f"{field}.recommended_action",
                    path,
                ),
                applies_to=_text_tuple(item.get("applies_to"), f"{field}.applies_to", path),
                confidence=_unit_number(item.get("confidence"), f"{field}.confidence", path),
                evidence_ids=_text_tuple(item.get("evidence_ids"), f"{field}.evidence_ids", path),
                status=_memory_status(item.get("status"), field=field, path=path),
                metadata=_mapping(item.get("metadata"), f"{field}.metadata", path),
            )
        )
    return tuple(parsed)


def _parse_audience_questions(
    raw: dict[str, Any],
    *,
    path: Path,
) -> tuple[AudienceQuestion, ...]:
    _document_header(raw, path=path)
    items = _item_mappings(raw.get("questions"), "questions", path)
    parsed: list[AudienceQuestion] = []
    seen: set[str] = set()
    for index, item in enumerate(items):
        field = f"questions[{index}]"
        parsed.append(
            AudienceQuestion(
                question_id=_unique_id(item, "question_id", field, path, seen),
                question=_required_text(item.get("question"), f"{field}.question", path),
                theme=_text(item.get("theme"), f"{field}.theme", path),
                intent=_text(item.get("intent"), f"{field}.intent", path),
                source=_text(item.get("source"), f"{field}.source", path) or "manual",
                priority=_unit_number(item.get("priority"), f"{field}.priority", path),
                evidence_ids=_text_tuple(item.get("evidence_ids"), f"{field}.evidence_ids", path),
                status=_memory_status(item.get("status"), field=field, path=path),
                metadata=_mapping(item.get("metadata"), f"{field}.metadata", path),
            )
        )
    return tuple(parsed)


def _decode_mapping(source: bytes, path: Path) -> dict[str, Any]:
    raw = yaml.safe_load(source.decode("utf-8"))
    if not isinstance(raw, dict):
        raise MemoryDocumentValidationError(f"{path} must contain a YAML mapping.")
    return raw


def _document_header(raw: dict[str, Any], *, path: Path) -> None:
    schema = raw.get("schema_version", SUPPORTED_SCHEMA_VERSION)
    if not isinstance(schema, int) or isinstance(schema, bool):
        raise MemoryDocumentValidationError(f"{path}: schema_version must be an integer.")
    if schema != SUPPORTED_SCHEMA_VERSION:
        raise MemoryDocumentValidationError(
            f"{path}: unsupported schema_version {schema}; expected {SUPPORTED_SCHEMA_VERSION}."
        )
    _document_version(raw, path=path)


def _document_version(raw: dict[str, Any], *, path: Path) -> int:
    version = raw.get("document_version", 1)
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise MemoryDocumentValidationError(f"{path}: document_version must be a positive integer.")
    return version


def _item_mappings(value: Any, field: str, path: Path) -> tuple[dict[str, Any], ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise MemoryDocumentValidationError(f"{path}: {field} must be a list.")
    items: list[dict[str, Any]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise MemoryDocumentValidationError(f"{path}: {field}[{index}] must be a mapping.")
        items.append(item)
    return tuple(items)


def _unique_id(
    item: dict[str, Any],
    key: str,
    field: str,
    path: Path,
    seen: set[str],
) -> str:
    item_id = _required_text(item.get(key) or item.get("id"), f"{field}.{key}", path)
    if item_id in seen:
        raise MemoryDocumentValidationError(f"{path}: duplicate {key} {item_id!r}.")
    seen.add(item_id)
    return item_id


def _memory_status(value: Any, *, field: str, path: Path) -> MemoryItemStatus:
    status = _status(
        value,
        field=f"{field}.status",
        path=path,
        allowed=MEMORY_ITEM_STATUSES,
        default="candidate",
    )
    return cast(MemoryItemStatus, status)


def _status(
    value: Any,
    *,
    field: str,
    path: Path,
    allowed: set[str],
    default: str,
) -> str:
    status = _text(value, field, path) or default
    if status not in allowed:
        raise MemoryDocumentValidationError(f"{path}: {field} must be one of {sorted(allowed)}.")
    return status


def _required_text(value: Any, field: str, path: Path) -> str:
    text = _text(value, field, path)
    if not text:
        raise MemoryDocumentValidationError(f"{path}: {field} is required.")
    return text


def _text(value: Any, field: str, path: Path) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise MemoryDocumentValidationError(f"{path}: {field} must be text.")
    return value.strip()


def _text_tuple(value: Any, field: str, path: Path) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise MemoryDocumentValidationError(f"{path}: {field} must be a list.")
    return tuple(
        text for index, item in enumerate(value) if (text := _text(item, f"{field}[{index}]", path))
    )


def _unit_number(value: Any, field: str, path: Path) -> float | None:
    if value is None:
        return None
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise MemoryDocumentValidationError(f"{path}: {field} must be a number.")
    number = float(value)
    if not 0 <= number <= 1:
        raise MemoryDocumentValidationError(f"{path}: {field} must be between 0 and 1.")
    return number


def _mapping(value: Any, field: str, path: Path) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise MemoryDocumentValidationError(f"{path}: {field} must be a mapping.")
    return dict(value)
