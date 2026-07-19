from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, cast

import yaml

from obify.domain import StrategyLesson, StrategyLessonCategory
from obify.intelligence.shared.io_safety import IntelligenceResourceLimitError, read_bounded_text
from obify.domain.channel_memory import MemoryItemStatus
from obify.storage import ChannelRef


LESSON_CATEGORIES = {"topic", "packaging", "retention", "audience", "format", "cadence"}
LESSON_STATUSES = {"candidate", "accepted", "rejected", "superseded"}


class StrategyLessonStoreError(ValueError):
    """Raised when the channel learning store is malformed or stale."""


class StrategyLessonVersionConflict(StrategyLessonStoreError):
    """Raised when a write targets an outdated learning-store version."""


@dataclass(frozen=True)
class StrategyLessonCollection:
    channel_id: str
    lessons: tuple[StrategyLesson, ...] = ()
    schema_version: int = 1
    document_version: int = 1


def load_strategy_lessons(channel: ChannelRef) -> StrategyLessonCollection | None:
    path = channel.strategy_lessons_path
    if not path.exists():
        return None
    try:
        raw = yaml.safe_load(read_bounded_text(path))
    except (IntelligenceResourceLimitError, yaml.YAMLError) as exc:
        raise StrategyLessonStoreError(f"Could not read {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise StrategyLessonStoreError(f"{path} must contain a YAML mapping.")
    schema = _positive_int(raw.get("schema_version", 1), "schema_version", path)
    if schema != 1:
        raise StrategyLessonStoreError(f"{path}: unsupported schema_version {schema}; expected 1.")
    version = _positive_int(raw.get("document_version", 1), "document_version", path)
    lessons_raw = raw.get("lessons")
    if not isinstance(lessons_raw, list):
        raise StrategyLessonStoreError(f"{path}: lessons must be a list.")
    lessons = tuple(
        _lesson_from_mapping(item, index=index, path=path) for index, item in enumerate(lessons_raw)
    )
    ids = [item.lesson_id for item in lessons]
    if len(ids) != len(set(ids)):
        raise StrategyLessonStoreError(f"{path}: lesson IDs must be unique.")
    return StrategyLessonCollection(
        channel_id=_text(raw.get("channel_id")) or channel.channel_id,
        lessons=lessons,
        schema_version=schema,
        document_version=version,
    )


def append_candidate_lessons(
    channel: ChannelRef,
    lessons: tuple[StrategyLesson, ...],
) -> StrategyLessonCollection:
    current = load_strategy_lessons(channel)
    existing = {item.lesson_id: item for item in current.lessons} if current else {}
    changed = False
    for lesson in lessons:
        candidate = replace(lesson, status="candidate", reviewed_at="", superseded_by="")
        prior = existing.get(candidate.lesson_id)
        if prior is not None:
            comparable_prior = replace(
                prior,
                status="candidate",
                reviewed_at="",
                superseded_by="",
            )
            if comparable_prior != candidate:
                raise StrategyLessonStoreError(
                    f"Lesson {candidate.lesson_id!r} already exists with different content."
                )
            continue
        existing[candidate.lesson_id] = candidate
        changed = True
    if current is not None and not changed:
        return current
    collection = StrategyLessonCollection(
        channel_id=channel.channel_id,
        lessons=tuple(sorted(existing.values(), key=lambda item: item.lesson_id)),
    )
    return write_strategy_lessons(
        channel,
        collection,
        expected_version=current.document_version if current else 0,
    )


def decide_strategy_lesson(
    channel: ChannelRef,
    lesson_id: str,
    *,
    status: MemoryItemStatus,
    superseded_by: str | None = None,
    reviewed_at: str | None = None,
) -> StrategyLessonCollection:
    if status not in {"accepted", "rejected", "superseded"}:
        raise StrategyLessonStoreError("Lesson decision must be accepted, rejected, or superseded.")
    current = load_strategy_lessons(channel)
    if current is None:
        raise StrategyLessonStoreError(
            f"No lesson store exists at {channel.strategy_lessons_path}."
        )
    ids = {item.lesson_id for item in current.lessons}
    if lesson_id not in ids:
        raise StrategyLessonStoreError(f"Unknown lesson {lesson_id!r}.")
    replacement = (superseded_by or "").strip()
    if status == "superseded":
        if not replacement:
            raise StrategyLessonStoreError("A superseded lesson requires --superseded-by.")
        if replacement == lesson_id or replacement not in ids:
            raise StrategyLessonStoreError("superseded_by must name another existing lesson.")
    elif replacement:
        raise StrategyLessonStoreError("--superseded-by is valid only with superseded status.")
    reviewed = reviewed_at or datetime.now(timezone.utc).date().isoformat()
    lessons = tuple(
        replace(item, status=status, reviewed_at=reviewed, superseded_by=replacement)
        if item.lesson_id == lesson_id
        else item
        for item in current.lessons
    )
    return write_strategy_lessons(
        channel,
        replace(current, lessons=lessons),
        expected_version=current.document_version,
    )


def write_strategy_lessons(
    channel: ChannelRef,
    collection: StrategyLessonCollection,
    *,
    expected_version: int | None = None,
) -> StrategyLessonCollection:
    path = channel.strategy_lessons_path
    current_source = path.read_bytes() if path.exists() else None
    current = load_strategy_lessons(channel) if current_source is not None else None
    current_version = current.document_version if current else 0
    if expected_version is not None and expected_version != current_version:
        raise StrategyLessonVersionConflict(
            f"{path} is version {current_version}, not expected version {expected_version}."
        )
    updated = replace(collection, schema_version=1, document_version=current_version + 1)
    payload = json.loads(json.dumps(asdict(updated), ensure_ascii=False))
    encoded = yaml.safe_dump(payload, sort_keys=False, allow_unicode=True).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    if current_source is not None:
        history = channel.analytics_dir / "history"
        history.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(current_source).hexdigest()[:12]
        history_path = history / f"lessons.v{current_version}.{digest}.yaml"
        if not history_path.exists():
            history_path.write_bytes(current_source)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(encoded)
    temporary.replace(path)
    return updated


def lesson_store_sha256(channel: ChannelRef) -> str:
    path = channel.strategy_lessons_path
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else ""


def _lesson_from_mapping(value: Any, *, index: int, path: Path) -> StrategyLesson:
    if not isinstance(value, dict):
        raise StrategyLessonStoreError(f"{path}: lessons[{index}] must be a mapping.")
    field = f"lessons[{index}]"
    category = _text(value.get("category"))
    status = _text(value.get("status")) or "candidate"
    if category not in LESSON_CATEGORIES:
        raise StrategyLessonStoreError(
            f"{path}: {field}.category must be one of {sorted(LESSON_CATEGORIES)}."
        )
    if status not in LESSON_STATUSES:
        raise StrategyLessonStoreError(
            f"{path}: {field}.status must be one of {sorted(LESSON_STATUSES)}."
        )
    confidence = _unit_number(value.get("confidence", 0), f"{field}.confidence", path)
    sample_size = _positive_int(value.get("sample_size", 1), f"{field}.sample_size", path)
    return StrategyLesson(
        lesson_id=_required_text(value.get("lesson_id"), f"{field}.lesson_id", path),
        category=cast(StrategyLessonCategory, category),
        statement=_required_text(value.get("statement"), f"{field}.statement", path),
        recommended_action=_text(value.get("recommended_action")),
        evidence_ids=_text_tuple(value.get("evidence_ids"), f"{field}.evidence_ids", path),
        confidence=confidence,
        sample_size=sample_size,
        applies_to=_text_tuple(value.get("applies_to"), f"{field}.applies_to", path),
        created_at=_text(value.get("created_at")),
        reviewed_at=_text(value.get("reviewed_at")),
        expires_at=_text(value.get("expires_at")),
        status=cast(MemoryItemStatus, status),
        superseded_by=_text(value.get("superseded_by")),
        metadata=_mapping(value.get("metadata"), f"{field}.metadata", path),
    )


def _required_text(value: Any, field: str, path: Path) -> str:
    text = _text(value)
    if not text:
        raise StrategyLessonStoreError(f"{path}: {field} is required.")
    return text


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _text_tuple(value: Any, field: str, path: Path) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise StrategyLessonStoreError(f"{path}: {field} must be a list.")
    return tuple(text for item in value if (text := _text(item)))


def _positive_int(value: Any, field: str, path: Path) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise StrategyLessonStoreError(f"{path}: {field} must be a positive integer.")
    return value


def _unit_number(value: Any, field: str, path: Path) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 <= value <= 1:
        raise StrategyLessonStoreError(f"{path}: {field} must be between 0 and 1.")
    return float(value)


def _mapping(value: Any, field: str, path: Path) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise StrategyLessonStoreError(f"{path}: {field} must be a mapping.")
    return dict(value)
