from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from obify.domain.market_intelligence import MarketProfile
from obify.intelligence.shared.io_safety import IntelligenceResourceLimitError, read_bounded_bytes
from obify.storage.channels import ChannelRef


SUPPORTED_SCHEMA_VERSION = 1
SUPPORTED_FORMATS = {"long_form", "shorts", "live", "all"}


class MarketProfileError(ValueError):
    """Raised when a channel market profile is malformed."""


@dataclass(frozen=True)
class LoadedMarketProfile:
    profile: MarketProfile
    source_path: str
    source_sha256: str


def load_market_profile(
    channel: ChannelRef,
    *,
    profile_path: str | Path | None = None,
) -> LoadedMarketProfile | None:
    """Load a channel market profile; absence is a supported no-op."""

    path = channel.strategy_path(profile_path or "strategy/market-profile.yaml")
    if not path.exists():
        return None
    try:
        source = read_bounded_bytes(path)
        raw = yaml.safe_load(source.decode("utf-8"))
    except (IntelligenceResourceLimitError, UnicodeError, yaml.YAMLError) as exc:
        raise MarketProfileError(f"Could not read {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise MarketProfileError(f"{path} must contain a YAML mapping.")

    profile = _parse_profile(raw, channel=channel, path=path)
    return LoadedMarketProfile(
        profile=profile,
        source_path=channel.relative_path(path),
        source_sha256=hashlib.sha256(source).hexdigest(),
    )


def _parse_profile(raw: dict[str, Any], *, channel: ChannelRef, path: Path) -> MarketProfile:
    supported = {
        "schema_version",
        "channel_id",
        "niche",
        "audience",
        "language",
        "regions",
        "formats",
        "horizon_days",
        "seed_topics",
        "seed_queries",
        "exclusions",
        "own_channel_id",
        "tracked_channel_ids",
        "objectives",
        "max_queries",
        "metadata",
    }
    unknown = sorted(set(raw) - supported)
    if unknown:
        raise MarketProfileError(f"{path} contains unsupported key(s): {', '.join(unknown)}")

    schema_version = _integer(raw.get("schema_version", 1), "schema_version", path)
    if schema_version != SUPPORTED_SCHEMA_VERSION:
        raise MarketProfileError(
            f"{path}: unsupported schema_version {schema_version}; expected {SUPPORTED_SCHEMA_VERSION}."
        )
    channel_id = _text(raw.get("channel_id", channel.channel_id), "channel_id", path)
    if channel_id != channel.channel_id:
        raise MarketProfileError(
            f"{path}: channel_id {channel_id!r} does not match {channel.channel_id!r}."
        )
    formats = _unique_texts(raw.get("formats", ["long_form"]), "formats", path)
    unsupported_formats = sorted(set(formats) - SUPPORTED_FORMATS)
    if unsupported_formats:
        raise MarketProfileError(
            f"{path}: unsupported format(s): {', '.join(unsupported_formats)}."
        )
    if "all" in formats and len(formats) > 1:
        raise MarketProfileError(f"{path}: format 'all' cannot be combined with other formats.")

    regions = tuple(value.upper() for value in _unique_texts(raw.get("regions"), "regions", path))
    invalid_regions = [value for value in regions if len(value) != 2 or not value.isalpha()]
    if invalid_regions:
        raise MarketProfileError(f"{path}: regions must use two-letter country codes.")

    seed_topics = _unique_texts(raw.get("seed_topics"), "seed_topics", path)
    seed_queries = _unique_texts(raw.get("seed_queries"), "seed_queries", path)
    own_channel_id = _optional_text(raw.get("own_channel_id"), "own_channel_id", path)
    if own_channel_id is not None and not re.fullmatch(r"UC[A-Za-z0-9_-]{22}", own_channel_id):
        raise MarketProfileError(
            f"{path}: own_channel_id must be a 24-character YouTube channel ID starting with UC."
        )
    tracked_channels = _unique_texts(raw.get("tracked_channel_ids"), "tracked_channel_ids", path)
    if not seed_topics and not seed_queries and not tracked_channels and own_channel_id is None:
        raise MarketProfileError(
            f"{path}: provide seed_topics, seed_queries, or tracked_channel_ids."
        )

    horizon_days = _integer(raw.get("horizon_days", 90), "horizon_days", path)
    if not 1 <= horizon_days <= 3_650:
        raise MarketProfileError(f"{path}: horizon_days must be between 1 and 3650.")
    max_queries = _integer(raw.get("max_queries", 20), "max_queries", path)
    if not 1 <= max_queries <= 100:
        raise MarketProfileError(f"{path}: max_queries must be between 1 and 100.")
    metadata = raw.get("metadata") or {}
    if not isinstance(metadata, dict):
        raise MarketProfileError(f"{path}: metadata must be a mapping.")

    return MarketProfile(
        schema_version=schema_version,
        channel_id=channel_id,
        niche=_text(raw.get("niche"), "niche", path),
        audience=_text(raw.get("audience"), "audience", path),
        language=_text(raw.get("language", "en"), "language", path),
        regions=regions,
        formats=formats,
        horizon_days=horizon_days,
        seed_topics=seed_topics,
        seed_queries=seed_queries,
        exclusions=_unique_texts(raw.get("exclusions"), "exclusions", path),
        own_channel_id=own_channel_id,
        tracked_channel_ids=tracked_channels,
        objectives=_unique_texts(raw.get("objectives"), "objectives", path),
        max_queries=max_queries,
        metadata=dict(metadata),
    )


def _unique_texts(value: Any, field: str, path: Path) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise MarketProfileError(f"{path}: {field} must be a list.")
    result: list[str] = []
    seen: set[str] = set()
    for index, item in enumerate(value):
        text = _text(item, f"{field}[{index}]", path)
        key = text.casefold()
        if key not in seen:
            seen.add(key)
            result.append(text)
    return tuple(result)


def _text(value: Any, field: str, path: Path) -> str:
    if not isinstance(value, str) or not value.strip():
        raise MarketProfileError(f"{path}: {field} must be a non-empty string.")
    return value.strip()


def _optional_text(value: Any, field: str, path: Path) -> str | None:
    if value is None:
        return None
    return _text(value, field, path)


def _integer(value: Any, field: str, path: Path) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise MarketProfileError(f"{path}: {field} must be an integer.")
    return value
