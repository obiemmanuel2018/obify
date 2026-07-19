from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any

from obify.domain.market_signals import MarketSignal, MarketSignalSet
from obify.intelligence.shared.io_safety import IntelligenceResourceLimitError, read_bounded_text
from obify.intelligence.market.collection.store import MarketStoreError
from obify.storage import ChannelRef


MAX_MARKET_SIGNAL_SET_BYTES = 20_000_000


def market_signal_store_root(channel: ChannelRef) -> Path:
    return channel.analytics_dir / "market-signals"


def current_market_signal_set_path(channel: ChannelRef) -> Path:
    return market_signal_store_root(channel) / "current.json"


def market_signal_set_path(channel: ChannelRef, signal_set_id: str) -> Path:
    if (
        not signal_set_id.startswith("market-signal-set-")
        or not signal_set_id.replace("-", "").isalnum()
    ):
        raise MarketStoreError(f"Unsafe market signal-set ID: {signal_set_id!r}")
    return market_signal_store_root(channel) / "runs" / f"{signal_set_id}.json"


def write_market_signal_set(channel: ChannelRef, signal_set: MarketSignalSet) -> Path:
    if signal_set.channel_id != channel.channel_id:
        raise MarketStoreError("Market signal-set channel does not match the target channel.")
    path = market_signal_set_path(channel, signal_set.signal_set_id)
    payload = asdict(signal_set)
    _write_json_atomic(path, payload)
    _write_json_atomic(current_market_signal_set_path(channel), payload)
    return path


def load_market_signal_set(
    channel: ChannelRef, signal_set_id: str | None = None
) -> MarketSignalSet | None:
    path = market_signal_set_path(channel, signal_set_id) if signal_set_id else current_market_signal_set_path(channel)
    if not path.exists():
        return None
    try:
        payload = json.loads(read_bounded_text(path, max_bytes=MAX_MARKET_SIGNAL_SET_BYTES))
    except (IntelligenceResourceLimitError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise MarketStoreError(f"Could not read market signal set {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise MarketStoreError(f"{path} must contain a JSON object.")
    try:
        result = MarketSignalSet(
            signal_set_id=str(payload["signal_set_id"]),
            channel_id=str(payload["channel_id"]),
            scan_id=str(payload["scan_id"]),
            evidence_map_id=str(payload["evidence_map_id"]),
            metric_families=_strings(payload.get("metric_families")),
            signals=tuple(_signal(value) for value in payload.get("signals", ())),
            generated_at=str(payload["generated_at"]),
            expires_at=str(payload["expires_at"]),
            delete_by=str(payload["delete_by"]),
            analysis_version=str(payload["analysis_version"]),
            youtube_derived_metrics_approval_id=str(payload["youtube_derived_metrics_approval_id"]),
            youtube_api_project_id=str(payload["youtube_api_project_id"]),
            youtube_policy_version=str(payload["youtube_policy_version"]),
            warnings=_strings(payload.get("warnings")),
            metadata=dict(payload.get("metadata") or {}),
            contains_derived_market_metrics=bool(
                payload.get("contains_derived_market_metrics", True)
            ),
            recommendation_ready=bool(payload.get("recommendation_ready", False)),
            creator_selection_required=bool(payload.get("creator_selection_required", True)),
            schema_version=int(payload.get("schema_version", 1)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise MarketStoreError(f"Malformed market signal set {path}: {exc}") from exc
    if result.channel_id != channel.channel_id:
        raise MarketStoreError(f"Market signal-set channel mismatch in {path}.")
    return result


def _signal(value: Any) -> MarketSignal:
    if not isinstance(value, dict):
        raise MarketStoreError("Market signals must be objects.")
    return MarketSignal(
        signal_id=str(value["signal_id"]),
        cluster_id=str(value["cluster_id"]),
        metric_family=str(value["metric_family"]),
        status=str(value["status"]),
        value=float(value["value"]) if value.get("value") is not None else None,
        unit=str(value.get("unit") or "index_0_1"),
        interpretation=str(value["interpretation"]),
        formula_id=str(value["formula_id"]),
        formula_version=str(value["formula_version"]),
        source_record_ids=_strings(value.get("source_record_ids")),
        counter_evidence_record_ids=_strings(value.get("counter_evidence_record_ids")),
        inputs=dict(value.get("inputs") or {}),
        warnings=_strings(value.get("warnings")),
        generated_at=str(value["generated_at"]),
        expires_at=str(value["expires_at"]),
        delete_by=str(value["delete_by"]),
        youtube_derived_metrics_approval_id=str(value["youtube_derived_metrics_approval_id"]),
        youtube_api_project_id=str(value["youtube_api_project_id"]),
        youtube_policy_version=str(value["youtube_policy_version"]),
        provenance_class=str(value.get("provenance_class") or "inference"),
        disclosure=str(value.get("disclosure") or "Obify-derived metric; not a YouTube metric."),
    )


def _strings(value: Any) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(str(item) for item in value if isinstance(item, str))


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
