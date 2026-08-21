from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path

from obify.intelligence.strategy.discovery import DiscoveryIdea, DiscoveryResult
from obify.domain.market_catalog import MarketEvidenceCatalog
from obify.domain.market_evidence import MarketEvidenceMap
from obify.storage import ChannelRef


def market_discovery_path(channel: ChannelRef) -> Path:
    return channel.root / "cache" / "discovery" / "market-evidence-ideas.json"


def evidence_map_to_discovery_result(
    evidence_map: MarketEvidenceMap,
    *,
    catalog: MarketEvidenceCatalog,
) -> DiscoveryResult:
    if evidence_map.scan_id != catalog.scan_id:
        raise ValueError("Market evidence map and catalog must come from the same scan.")
    item_by_id = {item.record_id: item for item in evidence_map.evidence_items}
    ideas = tuple(
        DiscoveryIdea(
            idea_id=f"market-{cluster.cluster_id}",
            title=cluster.label,
            summary=cluster.summary,
            angle=None,
            source_urls=tuple(
                dict.fromkeys(
                    item_by_id[record_id].source_url for record_id in cluster.source_record_ids
                )
            ),
            metadata={
                "source": "public_youtube_market_evidence",
                "scan_id": evidence_map.scan_id,
                "cluster_id": cluster.cluster_id,
                "source_record_ids": cluster.source_record_ids,
                "counter_evidence_record_ids": cluster.counter_evidence_record_ids,
                "query_ids": cluster.query_ids,
                "channel_ids": cluster.channel_ids,
                "content_formats": cluster.content_formats,
                "audience_phrases": cluster.audience_phrases,
                "interpretation_source": cluster.interpretation_source,
                "provenance_class": cluster.provenance_class,
                "expires_at": evidence_map.expires_at,
                "contains_derived_market_metrics": False,
            },
        )
        for cluster in evidence_map.clusters
    )
    return DiscoveryResult(
        channel_id=evidence_map.channel_id,
        prompt="Source-linked public YouTube topic clusters for creator review.",
        ideas=ideas,
        metadata={
            "source": "public_youtube_market_evidence",
            "scan_id": evidence_map.scan_id,
            "evidence_map_id": evidence_map.evidence_map_id,
            "catalog_path": catalog.catalog_path,
            "generated_at": evidence_map.generated_at,
            "expires_at": evidence_map.expires_at,
            "creator_selection_required": True,
            "contains_derived_market_metrics": False,
        },
    )


def write_market_discovery_result(channel: ChannelRef, result: DiscoveryResult) -> Path:
    if result.channel_id != channel.channel_id:
        raise ValueError("Market discovery result channel does not match the target channel.")
    path = market_discovery_path(channel)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(
        json.dumps(asdict(result), indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)
    return path
