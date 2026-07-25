from __future__ import annotations

import json
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, cast

import yaml

from obify.intelligence.shared.io_safety import (
    IntelligenceResourceLimitError,
    read_bounded_text,
)
from obify.intelligence.strategy.opportunity_preview_store import (
    load_opportunity_previews,
)
from obify.storage import ChannelRef


BacklogItemStatus = Literal["saved", "episode_created"]
CREATOR_BACKLOG_SCHEMA_VERSION = 1


class CreatorBacklogError(ValueError):
    """Raised when creator backlog state is missing, malformed, or stale."""


@dataclass(frozen=True)
class CreatorBacklogItem:
    opportunity_id: str
    preview_id: str
    evidence_map_id: str
    topic: str
    starting_title: str
    viewer_promise: str
    saved_at: str
    status: BacklogItemStatus = "saved"
    episode_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class CreatorVideoBacklog:
    channel_id: str
    items: tuple[CreatorBacklogItem, ...] = ()
    active_opportunity_id: str | None = None
    schema_version: int = CREATOR_BACKLOG_SCHEMA_VERSION
    document_version: int = 1


def creator_video_backlog_path(channel: ChannelRef) -> Path:
    return channel.strategy_dir / "content-backlog.yaml"


def load_creator_video_backlog(channel: ChannelRef) -> CreatorVideoBacklog | None:
    path = creator_video_backlog_path(channel)
    if not path.exists():
        return None
    try:
        value = yaml.safe_load(read_bounded_text(path, encoding="utf-8"))
    except (IntelligenceResourceLimitError, OSError, UnicodeError, yaml.YAMLError) as exc:
        raise CreatorBacklogError(f"Could not read {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise CreatorBacklogError(f"{path} must contain a YAML mapping.")
    try:
        schema_version = int(value.get("schema_version", 1))
        if schema_version != CREATOR_BACKLOG_SCHEMA_VERSION:
            raise CreatorBacklogError(f"{path}: unsupported schema_version {schema_version}.")
        items = tuple(_item(item) for item in _list(value.get("items")))
        backlog = CreatorVideoBacklog(
            channel_id=_required(value.get("channel_id"), "channel_id"),
            active_opportunity_id=_text(value.get("active_opportunity_id")),
            items=items,
            schema_version=schema_version,
            document_version=int(value.get("document_version", 1)),
        )
    except CreatorBacklogError:
        raise
    except (TypeError, ValueError) as exc:
        raise CreatorBacklogError(f"Malformed creator backlog {path}: {exc}") from exc
    if backlog.channel_id != channel.channel_id:
        raise CreatorBacklogError(f"Creator backlog channel mismatch in {path}.")
    if backlog.active_opportunity_id is not None and backlog.active_opportunity_id not in {
        item.opportunity_id for item in backlog.items
    }:
        raise CreatorBacklogError(f"{path}: active opportunity is not in the backlog.")
    return backlog


def save_creator_video_choices(
    channel: ChannelRef,
    opportunity_ids: tuple[str, ...],
    *,
    current_evidence_map_id: str,
    saved_at: str | None = None,
) -> CreatorVideoBacklog:
    """Save ready creator-visible opportunities without changing the ranked queue."""

    requested = tuple(dict.fromkeys(value.strip() for value in opportunity_ids if value.strip()))
    if not requested:
        raise CreatorBacklogError("Choose at least one video opportunity.")
    previews = load_opportunity_previews(channel)
    if previews is None or previews.evidence_map_id != current_evidence_map_id:
        raise CreatorBacklogError("The displayed recommendations are stale. Run next-video again.")
    preview_by_id = {item.opportunity_id: item for item in previews.previews}
    unknown = tuple(value for value in requested if value not in preview_by_id)
    if unknown:
        raise CreatorBacklogError(
            f"These opportunities are not in the current preview set: {', '.join(unknown)}."
        )
    not_ready = tuple(value for value in requested if preview_by_id[value].status != "ready")
    if not_ready:
        raise CreatorBacklogError(f"These opportunities still need review: {', '.join(not_ready)}.")

    current = load_creator_video_backlog(channel)
    existing = {item.opportunity_id: item for item in current.items} if current else {}
    timestamp = _timestamp(saved_at)
    for opportunity_id in requested:
        preview = preview_by_id[opportunity_id]
        prior = existing.get(opportunity_id)
        existing[opportunity_id] = CreatorBacklogItem(
            opportunity_id=opportunity_id,
            preview_id=preview.preview_id,
            evidence_map_id=previews.evidence_map_id,
            topic=preview.topic,
            starting_title=preview.title_directions[0],
            viewer_promise=preview.viewer_promise,
            saved_at=prior.saved_at if prior else timestamp,
            status=prior.status if prior else "saved",
            episode_ids=prior.episode_ids if prior else (),
        )
    ordered_ids = tuple(
        dict.fromkeys(
            (
                *((item.opportunity_id for item in current.items) if current else ()),
                *requested,
            )
        )
    )
    updated = CreatorVideoBacklog(
        channel_id=channel.channel_id,
        items=tuple(existing[value] for value in ordered_ids),
        active_opportunity_id=requested[0],
        document_version=(current.document_version + 1 if current else 1),
    )
    return _write(channel, updated)


def mark_creator_video_episode(
    channel: ChannelRef,
    opportunity_id: str,
    episode_id: str,
) -> CreatorVideoBacklog:
    backlog = load_creator_video_backlog(channel)
    if backlog is None:
        raise CreatorBacklogError("No creator video backlog exists yet.")
    found = False
    items = []
    for item in backlog.items:
        if item.opportunity_id != opportunity_id:
            items.append(item)
            continue
        found = True
        items.append(
            replace(
                item,
                status="episode_created",
                episode_ids=tuple(dict.fromkeys((*item.episode_ids, episode_id))),
            )
        )
    if not found:
        raise CreatorBacklogError(f"Unknown backlog opportunity {opportunity_id!r}.")
    return _write(
        channel,
        replace(
            backlog,
            items=tuple(items),
            active_opportunity_id=opportunity_id,
            document_version=backlog.document_version + 1,
        ),
    )


def _write(channel: ChannelRef, backlog: CreatorVideoBacklog) -> CreatorVideoBacklog:
    path = creator_video_backlog_path(channel)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.loads(json.dumps(asdict(backlog), ensure_ascii=False))
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    temporary.replace(path)
    return backlog


def _item(value: Any) -> CreatorBacklogItem:
    if not isinstance(value, dict):
        raise CreatorBacklogError("Creator backlog items must be mappings.")
    status = _text(value.get("status")) or "saved"
    if status not in {"saved", "episode_created"}:
        raise CreatorBacklogError(f"Unsupported creator backlog status {status!r}.")
    return CreatorBacklogItem(
        opportunity_id=_required(value.get("opportunity_id"), "opportunity_id"),
        preview_id=_required(value.get("preview_id"), "preview_id"),
        evidence_map_id=_required(value.get("evidence_map_id"), "evidence_map_id"),
        topic=_required(value.get("topic"), "topic"),
        starting_title=_required(value.get("starting_title"), "starting_title"),
        viewer_promise=_required(value.get("viewer_promise"), "viewer_promise"),
        saved_at=_required(value.get("saved_at"), "saved_at"),
        status=cast(BacklogItemStatus, status),
        episode_ids=tuple(
            text for item in _list(value.get("episode_ids")) if (text := _text(item))
        ),
    )


def _list(value: Any) -> list[Any]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise CreatorBacklogError("Expected a list.")
    return value


def _required(value: Any, field: str) -> str:
    text = _text(value)
    if not text:
        raise CreatorBacklogError(f"{field} is required.")
    return text


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    return " ".join(value.split()).strip() or None


def _timestamp(value: str | None) -> str:
    if value:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
    else:
        parsed = datetime.now(timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
