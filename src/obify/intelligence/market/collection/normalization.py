from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from obify.domain.market_intelligence import (
    PublicChannelRecord,
    PublicEvidenceLifecycle,
    PublicVideoRecord,
)


class MarketNormalizationError(ValueError):
    """Raised when an API item cannot satisfy the public-record contract."""


def evidence_lifecycle(*, retrieved_at: str, ttl_days: int) -> PublicEvidenceLifecycle:
    retrieved = _timestamp(retrieved_at)
    deadline = retrieved + timedelta(days=ttl_days)
    return PublicEvidenceLifecycle(
        retrieved_at=_iso_timestamp(retrieved),
        refresh_by=_iso_timestamp(deadline),
        delete_by=_iso_timestamp(deadline),
    )


def normalize_public_video(
    item: dict[str, Any],
    *,
    lifecycle: PublicEvidenceLifecycle,
) -> PublicVideoRecord:
    video_id = _required_text(item.get("id"), "video.id")
    snippet = _mapping(item.get("snippet"), "video.snippet")
    content = _optional_mapping(item.get("contentDetails"))
    return PublicVideoRecord(
        record_id=f"youtube-video-{video_id}",
        video_id=video_id,
        channel_id=_required_text(snippet.get("channelId"), "video.snippet.channelId"),
        title=_required_text(snippet.get("title"), "video.snippet.title"),
        description=_text(snippet.get("description")),
        published_at=_required_text(snippet.get("publishedAt"), "video.snippet.publishedAt"),
        duration=_optional_text(content.get("duration")),
        category_id=_optional_text(snippet.get("categoryId")),
        statistics=_statistics(item.get("statistics")),
        source_url=f"https://www.youtube.com/watch?v={video_id}",
        lifecycle=lifecycle,
        live_broadcast_content=_optional_text(snippet.get("liveBroadcastContent")),
        has_live_streaming_details=bool(_optional_mapping(item.get("liveStreamingDetails"))),
    )


def normalize_public_channel(
    item: dict[str, Any],
    *,
    lifecycle: PublicEvidenceLifecycle,
) -> PublicChannelRecord:
    channel_id = _required_text(item.get("id"), "channel.id")
    snippet = _mapping(item.get("snippet"), "channel.snippet")
    return PublicChannelRecord(
        record_id=f"youtube-channel-{channel_id}",
        channel_id=channel_id,
        title=_required_text(snippet.get("title"), "channel.snippet.title"),
        description=_text(snippet.get("description")),
        published_at=_optional_text(snippet.get("publishedAt")),
        country=_optional_text(snippet.get("country")),
        statistics=_statistics(item.get("statistics")),
        source_url=f"https://www.youtube.com/channel/{channel_id}",
        lifecycle=lifecycle,
    )


def uploads_playlist_id(item: dict[str, Any]) -> str | None:
    content = _optional_mapping(item.get("contentDetails"))
    related = _optional_mapping(content.get("relatedPlaylists"))
    return _optional_text(related.get("uploads"))


def playlist_video_ids(payload: dict[str, Any]) -> tuple[str, ...]:
    result: list[str] = []
    for item in _items(payload):
        content = _optional_mapping(item.get("contentDetails"))
        snippet = _optional_mapping(item.get("snippet"))
        resource = _optional_mapping(snippet.get("resourceId"))
        video_id = _optional_text(content.get("videoId")) or _optional_text(resource.get("videoId"))
        if video_id and video_id not in result:
            result.append(video_id)
    return tuple(result)


def search_video_ids(payload: dict[str, Any]) -> tuple[str, ...]:
    result: list[str] = []
    for item in _items(payload):
        identifier = _optional_mapping(item.get("id"))
        video_id = _optional_text(identifier.get("videoId"))
        if video_id and video_id not in result:
            result.append(video_id)
    return tuple(result)


def response_items(payload: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    return _items(payload)


def next_page_token(payload: dict[str, Any]) -> str | None:
    return _optional_text(payload.get("nextPageToken"))


def _statistics(value: Any) -> dict[str, int | None]:
    raw = _optional_mapping(value)
    result: dict[str, int | None] = {}
    for key, item in raw.items():
        if isinstance(item, bool):
            continue
        if isinstance(item, int):
            result[str(key)] = item
        elif isinstance(item, str):
            try:
                result[str(key)] = int(item)
            except ValueError:
                continue
    return result


def _items(payload: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    value = payload.get("items") or []
    if not isinstance(value, list):
        raise MarketNormalizationError("YouTube response items must be a list.")
    return tuple(item for item in value if isinstance(item, dict))


def _mapping(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise MarketNormalizationError(f"{field} must be an object.")
    return value


def _optional_mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _required_text(value: Any, field: str) -> str:
    text = _optional_text(value)
    if text is None:
        raise MarketNormalizationError(f"{field} must be a non-empty string.")
    return text


def _optional_text(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _timestamp(value: str) -> datetime:
    candidate = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise MarketNormalizationError("retrieved_at must be an ISO 8601 timestamp.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso_timestamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
