from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from obify.intelligence.strategy.discovery import DiscoveryIdea, DiscoveryResult
from obify.storage import ChannelRef


class DiscoveryInputError(ValueError):
    """Raised when saved discovery ideas cannot be normalized."""


def discovery_ideas_path(channel: ChannelRef) -> Path:
    return channel.root / "cache" / "discovery" / "ideas.json"


def load_discovery_result(channel: ChannelRef) -> DiscoveryResult | None:
    """Load the existing discovery artifact without calling a provider."""

    path = discovery_ideas_path(channel)
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise DiscoveryInputError(f"Could not read {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise DiscoveryInputError(f"{path} must contain a JSON object.")
    ideas_raw = raw.get("ideas")
    if not isinstance(ideas_raw, list):
        raise DiscoveryInputError(f"{path}: ideas must be a list.")
    ideas = tuple(_idea(item, index=index, path=path) for index, item in enumerate(ideas_raw))
    metadata = raw.get("metadata") if isinstance(raw.get("metadata"), dict) else {}
    return DiscoveryResult(
        channel_id=_text(raw.get("channel_id")) or channel.channel_id,
        prompt=_text(raw.get("prompt")),
        ideas=ideas,
        metadata=dict(metadata),
    )


def _idea(value: Any, *, index: int, path: Path) -> DiscoveryIdea:
    if not isinstance(value, dict):
        raise DiscoveryInputError(f"{path}: ideas[{index}] must be an object.")
    title = _text(value.get("title"))
    if not title:
        raise DiscoveryInputError(f"{path}: ideas[{index}].title is required.")
    idea_id = _text(value.get("idea_id") or value.get("id")) or f"idea-{index + 1:03d}"
    source_urls_raw = value.get("source_urls")
    if source_urls_raw is None:
        source_urls = ()
    elif isinstance(source_urls_raw, list):
        source_urls = tuple(_text(item) for item in source_urls_raw if _text(item))
    else:
        raise DiscoveryInputError(f"{path}: ideas[{index}].source_urls must be a list.")
    metadata = value.get("metadata") if isinstance(value.get("metadata"), dict) else {}
    return DiscoveryIdea(
        idea_id=idea_id,
        title=title,
        summary=_text(value.get("summary")) or title,
        angle=_text(value.get("angle")) or None,
        source_urls=source_urls,
        metadata=dict(metadata),
    )


def _text(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()
