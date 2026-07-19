from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any

import yaml

from obify.domain.market_operations import (
    MarketOperationsEvent,
    MarketOperationsPolicy,
    MarketOperationsStatus,
    MarketCleanupReport,
    MarketWatchEntry,
)
from obify.intelligence.shared.io_safety import IntelligenceResourceLimitError, read_bounded_text
from obify.intelligence.market.collection.store import MarketStoreError
from obify.storage import ChannelRef


MAX_MARKET_OPERATIONS_BYTES = 5_000_000


def market_operations_policy_path(channel: ChannelRef) -> Path:
    return channel.strategy_dir / "market-operations.yaml"


def market_operations_analytics_root(channel: ChannelRef) -> Path:
    return channel.analytics_dir / "market-operations"


def current_market_operations_status_path(channel: ChannelRef) -> Path:
    return market_operations_analytics_root(channel) / "current-status.json"


def load_market_operations_policy(channel: ChannelRef) -> MarketOperationsPolicy | None:
    path = market_operations_policy_path(channel)
    if not path.exists():
        return None
    try:
        raw = yaml.safe_load(read_bounded_text(path, max_bytes=MAX_MARKET_OPERATIONS_BYTES))
    except (IntelligenceResourceLimitError, OSError, UnicodeError, yaml.YAMLError) as exc:
        raise MarketStoreError(f"Could not read market operations policy {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise MarketStoreError(f"{path} must contain a YAML mapping.")
    supported = {
        "schema_version",
        "document_version",
        "channel_id",
        "scheduling_enabled",
        "refresh_interval_hours",
        "daily_search_request_budget",
        "daily_data_request_budget",
        "automatic_expiry_cleanup_enabled",
        "watchlist",
        "production_triggered",
        "publishing_triggered",
    }
    unknown = sorted(set(raw) - supported)
    if unknown:
        raise MarketStoreError(
            f"{path} contains unsupported key(s): {', '.join(unknown)}"
        )
    try:
        policy = MarketOperationsPolicy(
            channel_id=str(raw["channel_id"]),
            scheduling_enabled=_boolean(raw.get("scheduling_enabled", False), "scheduling_enabled"),
            refresh_interval_hours=_positive_int(
                raw.get("refresh_interval_hours", 168), "refresh_interval_hours"
            ),
            daily_search_request_budget=_positive_int(
                raw.get("daily_search_request_budget", 100),
                "daily_search_request_budget",
            ),
            daily_data_request_budget=_positive_int(
                raw.get("daily_data_request_budget", 1_000),
                "daily_data_request_budget",
            ),
            automatic_expiry_cleanup_enabled=_boolean(
                raw.get("automatic_expiry_cleanup_enabled", False),
                "automatic_expiry_cleanup_enabled",
            ),
            watchlist=tuple(_watch_entry(item) for item in raw.get("watchlist", ())),
            document_version=_positive_int(
                raw.get("document_version", 1), "document_version"
            ),
            schema_version=_positive_int(raw.get("schema_version", 1), "schema_version"),
            production_triggered=_boolean(
                raw.get("production_triggered", False), "production_triggered"
            ),
            publishing_triggered=_boolean(
                raw.get("publishing_triggered", False), "publishing_triggered"
            ),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise MarketStoreError(f"Malformed market operations policy {path}: {exc}") from exc
    if policy.channel_id != channel.channel_id:
        raise MarketStoreError(f"Market operations policy channel mismatch in {path}.")
    if policy.schema_version != 1:
        raise MarketStoreError(f"Unsupported market operations schema in {path}.")
    return policy


def write_market_operations_policy(
    channel: ChannelRef,
    policy: MarketOperationsPolicy,
    *,
    expected_version: int | None = None,
) -> Path:
    if policy.channel_id != channel.channel_id:
        raise MarketStoreError("Market operations policy channel does not match the target channel.")
    current = load_market_operations_policy(channel)
    current_version = current.document_version if current is not None else 0
    if expected_version is not None and current_version != expected_version:
        raise MarketStoreError(
            f"Market operations policy changed: expected v{expected_version}, found v{current_version}."
        )
    path = market_operations_policy_path(channel)
    _write_yaml_atomic(path, asdict(policy))
    return path


def write_market_operations_status(
    channel: ChannelRef,
    status: MarketOperationsStatus,
) -> Path:
    if status.channel_id != channel.channel_id:
        raise MarketStoreError("Market operations status channel does not match the target channel.")
    path = current_market_operations_status_path(channel)
    _write_json_atomic(path, asdict(status))
    return path


def write_market_operations_event(
    channel: ChannelRef,
    event: MarketOperationsEvent,
) -> Path:
    if event.channel_id != channel.channel_id:
        raise MarketStoreError("Market operations event channel does not match the target channel.")
    path = market_operations_analytics_root(channel) / "events" / f"{event.event_id}.json"
    if path.exists():
        try:
            existing = json.loads(read_bounded_text(path, max_bytes=MAX_MARKET_OPERATIONS_BYTES))
        except (IntelligenceResourceLimitError, OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise MarketStoreError(f"Could not read market operations event {path}: {exc}") from exc
        expected = json.loads(json.dumps(asdict(event), sort_keys=True, ensure_ascii=True))
        if existing != expected:
            raise MarketStoreError("Market operations events are immutable.")
        return path
    _write_json_atomic(path, asdict(event))
    return path


def write_market_operations_export(
    channel: ChannelRef,
    *,
    policy: MarketOperationsPolicy,
    status: MarketOperationsStatus,
    cleanup: MarketCleanupReport,
) -> Path:
    if status.channel_id != channel.channel_id or cleanup.channel_id != channel.channel_id:
        raise MarketStoreError("Market operations export channel does not match the target channel.")
    export_id = hashlib.sha256(
        f"{channel.channel_id}\n{status.status_id}\n{cleanup.cleanup_id}".encode("utf-8")
    ).hexdigest()[:24]
    path = market_operations_analytics_root(channel) / "exports" / f"market-ops-{export_id}.json"
    _write_json_atomic(
        path,
        {
            "schema_version": 1,
            "channel_id": channel.channel_id,
            "generated_at": status.evaluated_at,
            "policy": asdict(policy),
            "status": asdict(status),
            "cleanup_preview": asdict(cleanup),
            "contains_public_video_records": False,
            "contains_credentials": False,
            "production_triggered": False,
            "publishing_triggered": False,
        },
    )
    return path


def market_watch_entry_id(kind: str, value: str) -> str:
    digest = hashlib.sha256(f"{kind}\n{value.strip().casefold()}".encode("utf-8")).hexdigest()
    return f"market-watch-{digest[:20]}"


def _watch_entry(value: Any) -> MarketWatchEntry:
    if not isinstance(value, dict):
        raise MarketStoreError("Market watchlist entries must be mappings.")
    kind = str(value.get("kind") or "")
    if kind not in {"topic", "query", "channel"}:
        raise MarketStoreError("Market watch kind must be topic, query, or channel.")
    return MarketWatchEntry(
        entry_id=str(value["entry_id"]),
        kind=kind,
        value=str(value["value"]),
        enabled=_boolean(value.get("enabled", True), "watchlist.enabled"),
    )


def _boolean(value: Any, field_name: str) -> bool:
    if not isinstance(value, bool):
        raise MarketStoreError(f"{field_name} must be a boolean.")
    return value


def _positive_int(value: Any, field_name: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise MarketStoreError(f"{field_name} must be a positive integer.")
    return value


def _write_yaml_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        yaml.safe_dump(payload, sort_keys=False, allow_unicode=False),
        encoding="utf-8",
    )
    temporary.replace(path)


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
