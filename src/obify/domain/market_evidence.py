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
