from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, cast

import yaml

from obify.domain import NextVideoQueue, TopicOpportunity, TopicOpportunityStatus
from obify.intelligence.shared.io_safety import IntelligenceResourceLimitError, read_bounded_text
from obify.storage import ChannelRef


QUEUE_SCHEMA_VERSION = 1
OPPORTUNITY_STATUSES = {
    "candidate",
    "shortlisted",
    "selected",
    "produced",
    "rejected",
}


class RecommendationQueueError(ValueError):
    """Raised when a next-video queue is missing or malformed."""


class RecommendationQueueVersionConflict(ValueError):
    """Raised when a queue write targets an outdated version."""


def next_video_queue_path(channel: ChannelRef) -> Path:
    return channel.strategy_dir / "next-video-queue.yaml"


def load_next_video_queue(channel: ChannelRef) -> NextVideoQueue | None:
    path = next_video_queue_path(channel)
    if not path.exists():
        return None
    try:
        raw = yaml.safe_load(read_bounded_text(path, encoding="utf-8"))
    except (IntelligenceResourceLimitError, yaml.YAMLError) as exc:
        raise RecommendationQueueError(f"Could not read {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise RecommendationQueueError(f"{path} must contain a YAML mapping.")
    return _queue_from_mapping(raw, path=path, fallback_channel_id=channel.channel_id)


def write_next_video_queue(
    channel: ChannelRef,
    queue: NextVideoQueue,
    *,
    expected_version: int | None = None,
) -> NextVideoQueue:
    """Atomically persist a queue and archive the prior version."""

    path = next_video_queue_path(channel)
    current_source = path.read_bytes() if path.exists() else None
    current = load_next_video_queue(channel) if current_source is not None else None
    current_version = current.document_version if current is not None else 0
    if expected_version is not None and expected_version != current_version:
        raise RecommendationQueueVersionConflict(
            f"{path} is version {current_version}, not expected version {expected_version}."
        )
    updated = replace(
        queue,
        schema_version=QUEUE_SCHEMA_VERSION,
        document_version=current_version + 1,
    )
    _validate_queue(updated, path=path)
    payload = json.loads(json.dumps(asdict(updated), ensure_ascii=False))
    encoded = yaml.safe_dump(payload, sort_keys=False, allow_unicode=True).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    if current_source is not None:
        history_dir = channel.strategy_dir / "history"
        history_dir.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(current_source).hexdigest()[:12]
        history_path = history_dir / f"next-video-queue.v{current_version}.{digest}.yaml"
        if not history_path.exists():
            history_path.write_bytes(current_source)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_bytes(encoded)
    temporary.replace(path)
    return updated


def select_next_video_opportunity(
    channel: ChannelRef,
    opportunity_id: str,
    *,
    expected_version: int | None = None,
) -> NextVideoQueue:
    """Explicitly select one eligible queue item and persist a new version."""

    queue = load_next_video_queue(channel)
    if queue is None:
        raise RecommendationQueueError(
            f"No next-video queue exists at {next_video_queue_path(channel)}."
        )
    target = next(
        (item for item in queue.opportunities if item.opportunity_id == opportunity_id),
        None,
    )
    if target is None:
        raise RecommendationQueueError(f"Unknown opportunity {opportunity_id!r}.")
    if target.status in {"rejected", "produced"}:
        raise RecommendationQueueError(
            f"Opportunity {opportunity_id!r} has status {target.status!r} and cannot be selected."
        )
    opportunities = tuple(
        replace(item, status="selected")
        if item.opportunity_id == opportunity_id
        else replace(item, status="shortlisted")
        if item.status == "selected"
        else item
        for item in queue.opportunities
    )
    updated = replace(
        queue,
        selected_opportunity_id=opportunity_id,
        opportunities=opportunities,
        metadata={**queue.metadata, "selection_policy": "explicit"},
    )
    return write_next_video_queue(
        channel,
        updated,
        expected_version=queue.document_version if expected_version is None else expected_version,
    )


def _queue_from_mapping(
    raw: dict[str, Any],
    *,
    path: Path,
    fallback_channel_id: str,
) -> NextVideoQueue:
    schema_version = _positive_int(raw.get("schema_version", 1), "schema_version", path)
    if schema_version != QUEUE_SCHEMA_VERSION:
        raise RecommendationQueueError(
            f"{path}: unsupported schema_version {schema_version}; expected {QUEUE_SCHEMA_VERSION}."
        )
    document_version = _positive_int(
        raw.get("document_version", 1),
        "document_version",
        path,
    )
    opportunities_raw = raw.get("opportunities")
    if not isinstance(opportunities_raw, list):
        raise RecommendationQueueError(f"{path}: opportunities must be a list.")
    opportunities = tuple(
        _opportunity_from_mapping(item, index=index, path=path)
        for index, item in enumerate(opportunities_raw)
    )
    selected = _optional_text(raw.get("selected_opportunity_id"))
    queue = NextVideoQueue(
        channel_id=_optional_text(raw.get("channel_id")) or fallback_channel_id,
        opportunities=opportunities,
        schema_version=schema_version,
        document_version=document_version,
        selected_opportunity_id=selected,
        source_memory_version=_optional_text(raw.get("source_memory_version")) or "",
        generated_at=_optional_text(raw.get("generated_at")) or "",
        weights=_number_mapping(raw.get("weights"), "weights", path),
        metadata=_mapping(raw.get("metadata"), "metadata", path),
    )
    _validate_queue(queue, path=path)
    return queue


def _opportunity_from_mapping(value: Any, *, index: int, path: Path) -> TopicOpportunity:
    if not isinstance(value, dict):
        raise RecommendationQueueError(f"{path}: opportunities[{index}] must be a mapping.")
    field = f"opportunities[{index}]"
    opportunity_id = _required_text(value.get("opportunity_id"), f"{field}.opportunity_id", path)
    status = _optional_text(value.get("status")) or "candidate"
    if status not in OPPORTUNITY_STATUSES:
        raise RecommendationQueueError(
            f"{path}: {field}.status must be one of {sorted(OPPORTUNITY_STATUSES)}."
        )
    return TopicOpportunity(
        opportunity_id=opportunity_id,
        topic=_required_text(value.get("topic"), f"{field}.topic", path),
        angle=_optional_text(value.get("angle")) or "",
        audience_question=_optional_text(value.get("audience_question")) or "",
        target_viewer=_optional_text(value.get("target_viewer")) or "",
        viewer_tension=_optional_text(value.get("viewer_tension")) or "",
        viewer_promise=_optional_text(value.get("viewer_promise")) or "",
        click_trigger=_optional_text(value.get("click_trigger")) or "",
        payoff=_optional_text(value.get("payoff")) or "",
        title_directions=_text_tuple(
            value.get("title_directions"), f"{field}.title_directions", path
        ),
        thumbnail_concept=_optional_text(value.get("thumbnail_concept")) or "",
        title_thumbnail_relationship=_optional_text(value.get("title_thumbnail_relationship"))
        or "",
        opening_contract=_optional_text(value.get("opening_contract")) or "",
        retention_spine=_text_tuple(value.get("retention_spine"), f"{field}.retention_spine", path),
        must_cover_evidence=_text_tuple(
            value.get("must_cover_evidence"), f"{field}.must_cover_evidence", path
        ),
        visual_proof_opportunities=_text_tuple(
            value.get("visual_proof_opportunities"),
            f"{field}.visual_proof_opportunities",
            path,
        ),
        risks=_text_tuple(value.get("risks"), f"{field}.risks", path),
        constraints=_text_tuple(value.get("constraints"), f"{field}.constraints", path),
        applicable_lessons=_text_tuple(
            value.get("applicable_lessons"),
            f"{field}.applicable_lessons",
            path,
        ),
        evidence_ids=_text_tuple(value.get("evidence_ids"), f"{field}.evidence_ids", path),
        scores=_number_mapping(value.get("scores"), f"{field}.scores", path),
        overall_score=_optional_unit_number(
            value.get("overall_score"),
            f"{field}.overall_score",
            path,
        ),
        rationale=_optional_text(value.get("rationale")) or "",
        confidence=_optional_unit_number(value.get("confidence"), f"{field}.confidence", path),
        status=cast(TopicOpportunityStatus, status),
        metadata=_mapping(value.get("metadata"), f"{field}.metadata", path),
    )


def _validate_queue(queue: NextVideoQueue, *, path: Path) -> None:
    ids = [item.opportunity_id for item in queue.opportunities]
    if len(ids) != len(set(ids)):
        raise RecommendationQueueError(f"{path}: opportunity IDs must be unique.")
    selected_status_ids = [
        item.opportunity_id for item in queue.opportunities if item.status == "selected"
    ]
    if len(selected_status_ids) > 1:
        raise RecommendationQueueError(f"{path}: only one opportunity may be selected.")
    if queue.selected_opportunity_id is not None:
        if queue.selected_opportunity_id not in set(ids):
            raise RecommendationQueueError(
                f"{path}: selected opportunity {queue.selected_opportunity_id!r} is missing."
            )
        if selected_status_ids != [queue.selected_opportunity_id]:
            raise RecommendationQueueError(
                f"{path}: selected_opportunity_id and selected status disagree."
            )
    elif selected_status_ids:
        raise RecommendationQueueError(f"{path}: selected status requires selected_opportunity_id.")


def _positive_int(value: Any, field: str, path: Path) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise RecommendationQueueError(f"{path}: {field} must be a positive integer.")
    return value


def _required_text(value: Any, field: str, path: Path) -> str:
    text = _optional_text(value)
    if not text:
        raise RecommendationQueueError(f"{path}: {field} is required.")
    return text


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        return None
    return " ".join(value.split()).strip() or None


def _text_tuple(value: Any, field: str, path: Path) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise RecommendationQueueError(f"{path}: {field} must be a list.")
    return tuple(text for item in value if (text := _optional_text(item)))


def _mapping(value: Any, field: str, path: Path) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise RecommendationQueueError(f"{path}: {field} must be a mapping.")
    return dict(value)


def _number_mapping(value: Any, field: str, path: Path) -> dict[str, float]:
    mapping = _mapping(value, field, path)
    result: dict[str, float] = {}
    for key, number in mapping.items():
        if (
            not isinstance(key, str)
            or not isinstance(number, (int, float))
            or isinstance(number, bool)
        ):
            raise RecommendationQueueError(f"{path}: {field} must contain numeric values.")
        result[key] = float(number)
    return result


def _optional_unit_number(value: Any, field: str, path: Path) -> float | None:
    if value is None:
        return None
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise RecommendationQueueError(f"{path}: {field} must be a number.")
    number = float(value)
    if not 0 <= number <= 1:
        raise RecommendationQueueError(f"{path}: {field} must be between 0 and 1.")
    return number
