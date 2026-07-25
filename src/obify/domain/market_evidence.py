from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


MarketContentFormat = Literal[
    "long_form",
    "short_duration_candidate",
    "live",
    "unknown",
]
ClusterInterpretationSource = Literal["deterministic", "market_researcher_agent"]


@dataclass(frozen=True)
class MarketEvidenceItem:
    """Compact exact-source view used for topic interpretation."""

    record_id: str
    video_id: str
    channel_id: str
    title: str
    description: str
    published_at: str
    source_url: str
    query_ids: tuple[str, ...]
    content_format: MarketContentFormat


@dataclass(frozen=True)
class TopicCluster:
    """Editorial topic grouping with exact source membership and no score."""

    cluster_id: str
    label: str
    summary: str
    source_record_ids: tuple[str, ...]
    counter_evidence_record_ids: tuple[str, ...]
    query_ids: tuple[str, ...]
    channel_ids: tuple[str, ...]
    content_formats: tuple[MarketContentFormat, ...]
    audience_phrases: tuple[str, ...] = ()
    interpretation_source: ClusterInterpretationSource = "deterministic"
    provenance_class: Literal["inference"] = "inference"


@dataclass(frozen=True)
class MarketEvidenceBatchCheckpoint:
    """One contract-valid market-researcher batch safe to reuse within a scan."""

    fingerprint: str
    scan_id: str
    analysis_version: str
    agent_identity: dict[str, Any]
    record_ids: tuple[str, ...]
    clusters: tuple[TopicCluster, ...]
    unclustered_record_ids: tuple[str, ...]
    agent_trace: dict[str, Any]
    schema_version: int = 1

    def __post_init__(self) -> None:
        known = set(self.record_ids)
        if not self.fingerprint.startswith("market-analysis-batch-"):
            raise ValueError("market analysis batch fingerprint is invalid")
        if not self.scan_id.startswith("market-scan-"):
            raise ValueError("market analysis batch scan ID is invalid")
        if not self.analysis_version:
            raise ValueError("market analysis batch version cannot be empty")
        if not self.record_ids or len(known) != len(self.record_ids):
            raise ValueError("market analysis batch record IDs must be non-empty and unique")
        assigned: set[str] = set()
        for cluster in self.clusters:
            supporting = set(cluster.source_record_ids)
            counter = set(cluster.counter_evidence_record_ids)
            if cluster.interpretation_source != "market_researcher_agent":
                raise ValueError("market analysis batch can cache only agent clusters")
            if not supporting or supporting - known or counter - known:
                raise ValueError("market analysis batch cluster references invalid records")
            if assigned & supporting:
                raise ValueError("market analysis batch assigns a record more than once")
            assigned.update(supporting)
        unclustered = set(self.unclustered_record_ids)
        if len(unclustered) != len(self.unclustered_record_ids) or unclustered - known:
            raise ValueError("market analysis batch unclustered records are invalid")
        if assigned & unclustered or assigned | unclustered != known:
            raise ValueError("market analysis batch must account for every record exactly once")
        if self.agent_trace.get("status") != "accepted":
            raise ValueError("market analysis batch can cache only accepted agent output")


@dataclass(frozen=True)
class MarketEvidenceMap:
    """Expiring source-linked taxonomy over one public evidence catalog."""

    evidence_map_id: str
    scan_id: str
    channel_id: str
    generated_at: str
    expires_at: str
    analysis_version: str
    clusters: tuple[TopicCluster, ...]
    evidence_items: tuple[MarketEvidenceItem, ...]
    unclustered_record_ids: tuple[str, ...]
    warnings: tuple[str, ...]
    agent_trace: dict[str, Any] = field(default_factory=dict)
    contains_editorial_taxonomy: bool = True
    contains_derived_market_metrics: bool = False
    schema_version: int = 1

    def __post_init__(self) -> None:
        if self.contains_derived_market_metrics:
            raise ValueError("market evidence maps cannot contain derived market metrics")
        known_ids = tuple(item.record_id for item in self.evidence_items)
        known = set(known_ids)
        if len(known) != len(known_ids):
            raise ValueError("market evidence maps cannot contain duplicate evidence records")
        cluster_ids = tuple(cluster.cluster_id for cluster in self.clusters)
        if len(set(cluster_ids)) != len(cluster_ids):
            raise ValueError("market evidence maps cannot contain duplicate topic cluster IDs")
        referenced: set[str] = set()
        for cluster in self.clusters:
            supporting = set(cluster.source_record_ids)
            counter = set(cluster.counter_evidence_record_ids)
            if not supporting:
                raise ValueError(f"topic cluster {cluster.cluster_id} has no source records")
            if supporting - known or counter - known:
                raise ValueError(f"topic cluster {cluster.cluster_id} references unknown records")
            if supporting & counter:
                raise ValueError(
                    f"topic cluster {cluster.cluster_id} overlaps support and counter-evidence"
                )
            if referenced & supporting:
                raise ValueError("a source record cannot support multiple topic clusters")
            referenced.update(supporting)
        unclustered = set(self.unclustered_record_ids)
        if len(unclustered) != len(self.unclustered_record_ids):
            raise ValueError("market evidence maps cannot repeat unclustered record IDs")
        if unclustered - known:
            raise ValueError("evidence map contains unknown unclustered records")
        if referenced & unclustered:
            raise ValueError("clustered records cannot also be unclustered")
        if referenced | unclustered != known:
            raise ValueError("every evidence record must be clustered or explicitly unclustered")
