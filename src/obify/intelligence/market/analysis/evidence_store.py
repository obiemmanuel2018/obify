from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any

from obify.domain.market_evidence import (
    MarketEvidenceItem,
    MarketEvidenceMap,
    TopicCluster,
)
from obify.intelligence.shared.io_safety import IntelligenceResourceLimitError, read_bounded_text
from obify.intelligence.market.collection.store import MarketStoreError, market_store_paths
from obify.storage import ChannelRef


MAX_EVIDENCE_MAP_BYTES = 100_000_000


def market_evidence_map_path(channel: ChannelRef, scan_id: str) -> Path:
    return market_store_paths(channel).scan_dir(scan_id) / "evidence-map.json"


def current_market_evidence_map_path(channel: ChannelRef) -> Path:
    return market_store_paths(channel).root / "current-evidence-map.json"


def write_market_evidence_map(channel: ChannelRef, evidence_map: MarketEvidenceMap) -> Path:
    if evidence_map.channel_id != channel.channel_id:
        raise MarketStoreError("Market evidence-map channel does not match the target channel.")
    path = market_evidence_map_path(channel, evidence_map.scan_id)
    payload = asdict(evidence_map)
    _write_json_atomic(path, payload)
    _write_json_atomic(current_market_evidence_map_path(channel), payload)
    return path


def load_market_evidence_map(
    channel: ChannelRef, scan_id: str | None = None
) -> MarketEvidenceMap | None:
    path = market_evidence_map_path(channel, scan_id) if scan_id else current_market_evidence_map_path(channel)
    if not path.exists():
        return None
    try:
        payload = json.loads(read_bounded_text(path, max_bytes=MAX_EVIDENCE_MAP_BYTES))
    except (IntelligenceResourceLimitError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise MarketStoreError(f"Could not read market evidence map {path}: {exc}") from exc
    return _evidence_map_from_mapping(payload, path=path, channel=channel)


def _evidence_map_from_mapping(
    value: Any,
    *,
    path: Path,
    channel: ChannelRef,
) -> MarketEvidenceMap:
    if not isinstance(value, dict):
        raise MarketStoreError(f"{path} must contain a JSON object.")
    try:
        evidence_map = MarketEvidenceMap(
            evidence_map_id=str(value["evidence_map_id"]),
            scan_id=str(value["scan_id"]),
            channel_id=str(value["channel_id"]),
            generated_at=str(value["generated_at"]),
            expires_at=str(value["expires_at"]),
            analysis_version=str(value["analysis_version"]),
            clusters=tuple(_cluster(item) for item in value.get("clusters", ())),
            evidence_items=tuple(_item(item) for item in value.get("evidence_items", ())),
            unclustered_record_ids=_strings(value.get("unclustered_record_ids")),
            warnings=_strings(value.get("warnings")),
            agent_trace=dict(value.get("agent_trace") or {}),
            contains_editorial_taxonomy=bool(value.get("contains_editorial_taxonomy", True)),
            contains_derived_market_metrics=bool(
                value.get("contains_derived_market_metrics", False)
            ),
            schema_version=int(value.get("schema_version", 1)),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise MarketStoreError(f"Malformed market evidence map {path}: {exc}") from exc
    if evidence_map.channel_id != channel.channel_id:
        raise MarketStoreError(f"Market evidence-map channel mismatch in {path}.")
    return evidence_map


def _cluster(value: Any) -> TopicCluster:
    if not isinstance(value, dict):
        raise MarketStoreError("Market topic clusters must be objects.")
    return TopicCluster(
        cluster_id=str(value["cluster_id"]),
        label=str(value["label"]),
        summary=str(value["summary"]),
        source_record_ids=_strings(value.get("source_record_ids")),
        counter_evidence_record_ids=_strings(value.get("counter_evidence_record_ids")),
        query_ids=_strings(value.get("query_ids")),
        channel_ids=_strings(value.get("channel_ids")),
        content_formats=_strings(value.get("content_formats")),
        audience_phrases=_strings(value.get("audience_phrases")),
        interpretation_source=str(value.get("interpretation_source") or "deterministic"),
        provenance_class=str(value.get("provenance_class") or "inference"),
    )


def _item(value: Any) -> MarketEvidenceItem:
    if not isinstance(value, dict):
        raise MarketStoreError("Market evidence items must be objects.")
    return MarketEvidenceItem(
        record_id=str(value["record_id"]),
        video_id=str(value["video_id"]),
        channel_id=str(value["channel_id"]),
        title=str(value["title"]),
        description=str(value.get("description") or ""),
        published_at=str(value["published_at"]),
        source_url=str(value["source_url"]),
        query_ids=_strings(value.get("query_ids")),
        content_format=str(value.get("content_format") or "unknown"),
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
