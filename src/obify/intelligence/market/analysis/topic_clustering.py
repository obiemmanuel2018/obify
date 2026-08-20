from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from obify.agents import (
    AgentContractError,
    AgentInput,
    CreativeAgent,
    agent_trace_metadata,
    build_agent_creative_brief,
    validated_intent,
)
from obify.agents.runtime import run_agent_with_timeout
from obify.agents.structured_outputs import MarketResearcherIntentOutput
from obify.domain.market_catalog import MarketEvidenceCatalog
from obify.domain.market_evidence import (
    ClusterInterpretationSource,
    MarketContentFormat,
    MarketEvidenceItem,
    MarketEvidenceBatchCheckpoint,
    MarketEvidenceMap,
    TopicCluster,
)
from obify.domain.market_intelligence import MarketProfile, PublicVideoRecord
from obify.intelligence.market.collection.query_plan import MarketResearchPlan
from obify.intelligence.market.analysis.evidence_store import MarketEvidenceBatchCache


ANALYSIS_VERSION = "market-evidence-map-v2"
BATCH_ANALYSIS_VERSION = "market-evidence-batch-v1"
DEFAULT_MAX_AGENT_RECORDS = 200
DEFAULT_AGENT_BATCH_SIZE = 25
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = {
    "a",
    "about",
    "and",
    "are",
    "as",
    "at",
    "be",
    "best",
    "but",
    "by",
    "can",
    "do",
    "for",
    "from",
    "how",
    "in",
    "is",
    "it",
    "more",
    "of",
    "on",
    "or",
    "that",
    "the",
    "this",
    "to",
    "video",
    "what",
    "when",
    "why",
    "with",
    "you",
    "your",
}


class TopicClusteringError(ValueError):
    """Raised when source-linked topic interpretation violates its contract."""


@dataclass(frozen=True)
class TopicClusteringOptions:
    generated_at: str = ""
    max_records: int = DEFAULT_MAX_AGENT_RECORDS
    agent_timeout_sec: float = 300.0
    agent_fallback: str = "block"
    agent_batch_size: int | None = None
    agent_max_attempts: int = 1
    batch_progress: Callable[[int, int], None] | None = None
    batch_cache: MarketEvidenceBatchCache | None = None
    batch_reuse_progress: Callable[[int, int], None] | None = None
    role_direction: str | None = None


def build_market_evidence_map(
    catalog: MarketEvidenceCatalog,
    *,
    profile: MarketProfile,
    research_plan: MarketResearchPlan,
    agent: CreativeAgent | None = None,
    base_evidence_map: MarketEvidenceMap | None = None,
    options: TopicClusteringOptions | None = None,
) -> MarketEvidenceMap:
    """Build an editorial taxonomy while retaining exact public-source linkage."""

    options = options or TopicClusteringOptions()
    if options.max_records < 1 or options.max_records > 1_000:
        raise TopicClusteringError("max_records must be between 1 and 1000")
    if options.agent_fallback not in {"block", "warn"}:
        raise TopicClusteringError("agent_fallback must be block or warn")
    agent_batch_size = options.agent_batch_size or DEFAULT_AGENT_BATCH_SIZE
    if not 1 <= agent_batch_size <= DEFAULT_AGENT_BATCH_SIZE:
        raise TopicClusteringError(
            f"agent_batch_size must be between 1 and {DEFAULT_AGENT_BATCH_SIZE}"
        )
    if not 1 <= options.agent_max_attempts <= 3:
        raise TopicClusteringError("agent_max_attempts must be between 1 and 3")
    generated_at = _timestamp(options.generated_at)
    query_formats = {query.query_id: query.content_format for query in research_plan.queries}
    query_ids_by_video = _query_ids_by_video(catalog.query_video_ids)
    items = tuple(
        _evidence_item(
            record,
            query_ids=query_ids_by_video.get(record.video_id, ()),
            query_formats=query_formats,
        )
        for record in catalog.videos
    )
    own_video_ids = (
        set(catalog.tracked_channel_video_ids.get(catalog.own_channel_id, ()))
        if catalog.own_channel_id is not None
        else set()
    )
    own_items = tuple(item for item in items if item.video_id in own_video_ids)
    market_items = tuple(item for item in items if item.video_id not in own_video_ids)
    selected, record_limit_omissions = _stratified_sample(
        market_items,
        limit=options.max_records,
        generated_at=generated_at,
        horizon_days=profile.horizon_days,
    )
    omitted = (*tuple(item.record_id for item in own_items), *record_limit_omissions)
    preserved_clusters = _reusable_agent_clusters(base_evidence_map, catalog=catalog)
    preserved_ids = {
        record_id for cluster in preserved_clusters for record_id in cluster.source_record_ids
    }
    selected = tuple(item for item in selected if item.record_id not in preserved_ids)
    record_limit_omissions = tuple(
        record_id for record_id in record_limit_omissions if record_id not in preserved_ids
    )
    omitted = tuple(record_id for record_id in omitted if record_id not in preserved_ids)
    warnings: list[str] = []
    if own_items:
        warnings.append(
            f"{len(own_items)} own-channel upload(s) were reserved for channel coverage "
            "grounding and excluded from market clustering."
        )
    if record_limit_omissions:
        warnings.append(
            f"{len(record_limit_omissions)} record(s) were left unclustered by the "
            "configured record limit."
        )

    agent_trace: dict[str, Any] = {}
    if agent is None or not selected:
        clusters = (*preserved_clusters, *_deterministic_clusters(selected))
        unclustered = omitted
        if agent is not None and preserved_clusters and not selected:
            agent_trace = {
                "agent_role": "market_researcher",
                "agent_source": agent.name,
                "status": "accepted",
                "preserved_agent_clusters": len(preserved_clusters),
                "preserved_agent_records": len(preserved_ids),
            }
    else:
        try:
            new_clusters, agent_unclustered, agent_trace = _agent_clusters(
                selected,
                scan_id=catalog.scan_id,
                profile=profile,
                agent=agent,
                timeout_sec=options.agent_timeout_sec,
                fallback_policy=options.agent_fallback,
                batch_size=agent_batch_size,
                max_attempts=options.agent_max_attempts,
                batch_cache=options.batch_cache,
                batch_reuse_progress=options.batch_reuse_progress,
                batch_progress=options.batch_progress,
                role_direction=options.role_direction,
            )
            if len(new_clusters) > 1 and agent_trace.get("status") == "accepted":
                try:
                    new_clusters, agent_unclustered, reconciliation_trace = (
                        _reconcile_agent_clusters(
                            selected,
                            initial_clusters=new_clusters,
                            profile=profile,
                            agent=agent,
                            timeout_sec=options.agent_timeout_sec,
                            role_direction=options.role_direction,
                        )
                    )
                    agent_trace = {
                        **agent_trace,
                        "reconciliation": reconciliation_trace,
                        "reconciliation_version": ANALYSIS_VERSION,
                    }
                except (
                    AgentContractError,
                    TopicClusteringError,
                    TimeoutError,
                    RuntimeError,
                ) as exc:
                    if options.agent_fallback == "block":
                        raise
                    warnings.append(
                        f"Cross-batch reconciliation was unavailable; batch clusters were kept: {exc}"
                    )
                    agent_trace = {
                        **agent_trace,
                        "reconciliation": {"status": "rejected", "reason": str(exc)},
                    }
            clusters = (*preserved_clusters, *new_clusters)
            unclustered = (*agent_unclustered, *omitted)
            if preserved_clusters:
                agent_trace = {
                    **agent_trace,
                    "preserved_agent_clusters": len(preserved_clusters),
                    "preserved_agent_records": len(preserved_ids),
                }
            if agent_trace.get("status") in {"partial", "rejected"}:
                rejected_batches = int(agent_trace.get("rejected_batches", 1))
                reasons = "; ".join(agent_trace.get("fallback_reasons", ()))
                warnings.append(
                    "market_researcher agent output was rejected for "
                    f"{rejected_batches} batch(es); deterministic clustering used for "
                    f"those batches: {reasons}"
                )
        except (AgentContractError, TopicClusteringError, TimeoutError, RuntimeError) as exc:
            if options.agent_fallback == "block":
                raise TopicClusteringError(
                    f"market_researcher agent output was rejected: {exc}"
                ) from exc
            warnings.append(
                f"market_researcher agent output was rejected; deterministic clustering used: {exc}"
            )
            clusters = (*preserved_clusters, *_deterministic_clusters(selected))
            unclustered = omitted
            agent_trace = {
                "agent_role": "market_researcher",
                "status": "rejected",
                "reason": str(exc),
                "fallback": "deterministic_clustering",
            }

    warnings.extend(_cluster_concentration_warnings(clusters, items=items))

    map_material = json.dumps(
        {
            "scan_id": catalog.scan_id,
            "analysis_version": ANALYSIS_VERSION,
            "clusters": tuple(
                {
                    "cluster_id": cluster.cluster_id,
                    "summary": cluster.summary,
                    "counter_evidence_record_ids": cluster.counter_evidence_record_ids,
                    "audience_phrases": cluster.audience_phrases,
                    "interpretation_source": cluster.interpretation_source,
                }
                for cluster in clusters
            ),
            "unclustered_record_ids": tuple(dict.fromkeys(unclustered)),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    evidence_map_id = (
        "market-evidence-map-" + hashlib.sha256(map_material.encode("utf-8")).hexdigest()[:16]
    )
    return MarketEvidenceMap(
        evidence_map_id=evidence_map_id,
        scan_id=catalog.scan_id,
        channel_id=catalog.channel_id,
        generated_at=generated_at,
        expires_at=catalog.expires_at,
        analysis_version=ANALYSIS_VERSION,
        clusters=clusters,
        evidence_items=items,
        unclustered_record_ids=tuple(dict.fromkeys(unclustered)),
        warnings=tuple(warnings),
        agent_trace=agent_trace,
    )


def _reusable_agent_clusters(
    evidence_map: MarketEvidenceMap | None,
    *,
    catalog: MarketEvidenceCatalog,
) -> tuple[TopicCluster, ...]:
    if (
        evidence_map is None
        or evidence_map.scan_id != catalog.scan_id
        or evidence_map.channel_id != catalog.channel_id
        or evidence_map.analysis_version != ANALYSIS_VERSION
    ):
        return ()
    known = {record.record_id for record in catalog.videos}
    return tuple(
        cluster
        for cluster in evidence_map.clusters
        if cluster.interpretation_source == "market_researcher_agent"
        and set(cluster.source_record_ids).issubset(known)
        and set(cluster.counter_evidence_record_ids).issubset(known)
    )


def _agent_clusters(
    items: tuple[MarketEvidenceItem, ...],
    *,
    profile: MarketProfile,
    scan_id: str,
    agent: CreativeAgent,
    timeout_sec: float,
    fallback_policy: str,
    batch_size: int,
    max_attempts: int,
    batch_progress: Callable[[int, int], None] | None,
    batch_cache: MarketEvidenceBatchCache | None,
    batch_reuse_progress: Callable[[int, int], None] | None,
    role_direction: str | None,
) -> tuple[tuple[TopicCluster, ...], tuple[str, ...], dict[str, Any]]:
    if agent.role != "market_researcher":
        raise TopicClusteringError(f"expected market_researcher agent, got {agent.role}")
    batches = tuple(items[index : index + batch_size] for index in range(0, len(items), batch_size))
    clusters: list[TopicCluster] = []
    unclustered: list[str] = []
    traces: list[dict[str, Any]] = []
    for batch_number, batch in enumerate(batches, start=1):
        fingerprint, agent_identity = _agent_batch_fingerprint(
            batch,
            scan_id=scan_id,
            profile=profile,
            agent=agent,
            role_direction=role_direction,
        )
        checkpoint = batch_cache.load(fingerprint) if batch_cache is not None else None
        record_ids = tuple(item.record_id for item in batch)
        if (
            checkpoint is not None
            and checkpoint.record_ids == record_ids
            and checkpoint.scan_id == scan_id
            and checkpoint.analysis_version == BATCH_ANALYSIS_VERSION
            and checkpoint.agent_identity == agent_identity
        ):
            batch_clusters = checkpoint.clusters
            batch_unclustered = checkpoint.unclustered_record_ids
            trace = {
                **checkpoint.agent_trace,
                "cache_reused": True,
            }
            if batch_reuse_progress is not None:
                batch_reuse_progress(batch_number, len(batches))
        else:
            if batch_progress is not None:
                batch_progress(batch_number, len(batches))
            try:
                batch_clusters, batch_unclustered, trace = _agent_cluster_batch_with_retries(
                    batch,
                    profile=profile,
                    agent=agent,
                    timeout_sec=timeout_sec,
                    max_attempts=max_attempts,
                    role_direction=role_direction,
                )
            except (AgentContractError, TopicClusteringError, TimeoutError, RuntimeError) as exc:
                if fallback_policy == "block":
                    raise
                batch_clusters = _deterministic_clusters(batch)
                batch_unclustered = ()
                trace = {
                    "agent_role": "market_researcher",
                    "agent_source": agent.name,
                    "status": "rejected",
                    "reason": str(exc),
                    "fallback": "deterministic_clustering",
                }
            else:
                if batch_cache is not None:
                    try:
                        batch_cache.write(
                            MarketEvidenceBatchCheckpoint(
                                fingerprint=fingerprint,
                                scan_id=scan_id,
                                analysis_version=BATCH_ANALYSIS_VERSION,
                                agent_identity=agent_identity,
                                record_ids=record_ids,
                                clusters=batch_clusters,
                                unclustered_record_ids=batch_unclustered,
                                agent_trace=trace,
                            )
                        )
                    except (OSError, ValueError) as exc:
                        trace = {**trace, "checkpoint_write_error": str(exc)}
        clusters.extend(batch_clusters)
        unclustered.extend(batch_unclustered)
        traces.append(trace)
    return tuple(clusters), tuple(unclustered), _aggregate_agent_traces(traces, agent=agent)


def _agent_batch_fingerprint(
    items: tuple[MarketEvidenceItem, ...],
    *,
    scan_id: str,
    profile: MarketProfile,
    agent: CreativeAgent,
    role_direction: str | None,
) -> tuple[str, dict[str, Any]]:
    temperature = getattr(agent, "temperature", None)
    agent_identity: dict[str, Any] = {
        "type": f"{agent.__class__.__module__}.{agent.__class__.__qualname__}",
        "name": agent.name,
        "role": agent.role,
        "provider": str(getattr(agent, "provider", "")),
        "model": str(getattr(agent, "model", "")),
        "temperature": (
            float(temperature)
            if isinstance(temperature, (int, float)) and not isinstance(temperature, bool)
            else None
        ),
    }
    creative_brief_fingerprint = _market_creative_brief(
        profile, role_direction
    ).fingerprint
    material = json.dumps(
        {
            "scan_id": scan_id,
            "analysis_version": BATCH_ANALYSIS_VERSION,
            "profile": asdict(profile),
            "agent": agent_identity,
            "creative_brief_fingerprint": creative_brief_fingerprint,
            "records": tuple(_agent_record(item) for item in items),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:24]
    return f"market-analysis-batch-{digest}", agent_identity


def _agent_cluster_batch_with_retries(
    items: tuple[MarketEvidenceItem, ...],
    *,
    profile: MarketProfile,
    agent: CreativeAgent,
    timeout_sec: float,
    max_attempts: int,
    role_direction: str | None,
) -> tuple[tuple[TopicCluster, ...], tuple[str, ...], dict[str, Any]]:
    for attempt in range(1, max_attempts + 1):
        try:
            clusters, unclustered, trace = _agent_cluster_batch(
                items,
                profile=profile,
                agent=agent,
                timeout_sec=timeout_sec,
                role_direction=role_direction,
            )
            return clusters, unclustered, {**trace, "batch_attempts": attempt}
        except (AgentContractError, TopicClusteringError, TimeoutError, RuntimeError):
            if attempt == max_attempts:
                raise
    raise AssertionError("unreachable market researcher retry state")


def _agent_cluster_batch(
    items: tuple[MarketEvidenceItem, ...],
    *,
    profile: MarketProfile,
    agent: CreativeAgent,
    timeout_sec: float,
    role_direction: str | None,
) -> tuple[tuple[TopicCluster, ...], tuple[str, ...], dict[str, Any]]:
    context = {
        "market_profile": {
            "niche": profile.niche,
            "audience": profile.audience,
            "objectives": profile.objectives,
            "exclusions": profile.exclusions,
        },
        "records": tuple(_agent_record(item) for item in items),
    }
    constraints = (
        "Use only supplied record IDs.",
        "Each record may support at most one cluster.",
        "Audience phrases must be exact substrings from supplied titles or descriptions.",
        "Do not calculate scores, momentum, engagement, demand, or competitor performance.",
        "Assign a supplied record to at most one cluster; Obify derives unclustered IDs.",
    )
    result = run_agent_with_timeout(
        agent,
        AgentInput(
            role="market_researcher",
            creative_brief=_market_creative_brief(profile, role_direction),
            task="Organize current public YouTube records into source-linked editorial topics.",
            context=context,
            constraints=constraints,
        ),
        timeout_sec=timeout_sec,
    )
    return _validated_agent_clusters(result, items=items, agent=agent)


def _reconcile_agent_clusters(
    items: tuple[MarketEvidenceItem, ...],
    *,
    initial_clusters: tuple[TopicCluster, ...],
    profile: MarketProfile,
    agent: CreativeAgent,
    timeout_sec: float,
    role_direction: str | None,
) -> tuple[tuple[TopicCluster, ...], tuple[str, ...], dict[str, Any]]:
    """Merge semantically equivalent clusters after all cached batches complete."""

    result = run_agent_with_timeout(
        agent,
        AgentInput(
            role="market_researcher",
            creative_brief=_market_creative_brief(profile, role_direction),
            task=(
                "Reconcile the supplied batch-level topic clusters into one coherent market "
                "taxonomy. Merge equivalent topics while preserving exact record membership."
            ),
            context={
                "market_profile": {
                    "niche": profile.niche,
                    "audience": profile.audience,
                    "objectives": profile.objectives,
                    "exclusions": profile.exclusions,
                },
                "records": tuple(_agent_record(item) for item in items),
                "batch_clusters": tuple(
                    {
                        "cluster_id": cluster.cluster_id,
                        "label": cluster.label,
                        "summary": cluster.summary,
                        "source_record_ids": cluster.source_record_ids,
                        "audience_phrases": cluster.audience_phrases,
                    }
                    for cluster in initial_clusters
                ),
            },
            constraints=(
                "Merge semantically equivalent clusters across batches.",
                "Use only supplied record IDs and assign each at most once.",
                "Assign each record to at most one cluster; Obify derives unclustered IDs.",
                "Preserve genuinely distinct audience problems as separate clusters.",
                "Do not calculate demand, trends, engagement, scores, or expected performance.",
            ),
        ),
        timeout_sec=timeout_sec,
    )
    clusters, unclustered, trace = _validated_agent_clusters(result, items=items, agent=agent)
    return clusters, unclustered, {**trace, "input_cluster_count": len(initial_clusters)}


def _aggregate_agent_traces(
    traces: list[dict[str, Any]], *, agent: CreativeAgent
) -> dict[str, Any]:
    accepted = [trace for trace in traces if trace.get("status") == "accepted"]
    rejected = [trace for trace in traces if trace.get("status") != "accepted"]
    confidences = [
        float(trace["agent_confidence"])
        for trace in accepted
        if isinstance(trace.get("agent_confidence"), (int, float))
    ]
    latencies = [
        float(trace["agent_latency_sec"])
        for trace in accepted
        if isinstance(trace.get("agent_latency_sec"), (int, float))
    ]
    costs = [
        float(trace["agent_estimated_cost_usd"])
        for trace in accepted
        if isinstance(trace.get("agent_estimated_cost_usd"), (int, float))
    ]
    message_codes = tuple(
        dict.fromkeys(
            code
            for trace in accepted
            for code in trace.get("agent_message_codes", ())
            if isinstance(code, str)
        )
    )
    providers = {
        trace["agent_provider"]
        for trace in accepted
        if isinstance(trace.get("agent_provider"), str)
    }
    models = {
        trace["agent_model"] for trace in accepted if isinstance(trace.get("agent_model"), str)
    }
    contract_repairs = tuple(
        dict.fromkeys(
            repair
            for trace in accepted
            for repair in trace.get("contract_repairs", ())
            if isinstance(repair, str)
        )
    )
    fallback_reasons = tuple(str(trace["reason"]) for trace in rejected if trace.get("reason"))
    reused_batches = sum(bool(trace.get("cache_reused")) for trace in accepted)
    checkpoint_write_errors = tuple(
        str(trace["checkpoint_write_error"])
        for trace in accepted
        if trace.get("checkpoint_write_error")
    )
    status = "accepted" if not rejected else "rejected" if not accepted else "partial"
    aggregate: dict[str, Any] = {
        "agent_role": "market_researcher",
        "agent_source": agent.name,
        "agent_confidence": min(confidences) if confidences else None,
        "agent_message_codes": message_codes,
        "status": status,
        "agent_batches": len(traces),
        "accepted_batches": len(accepted),
        "rejected_batches": len(rejected),
        "reused_batches": reused_batches,
        "executed_batches": len(traces) - reused_batches,
        "agent_attempts": sum(int(trace.get("agent_attempts", 1)) for trace in traces),
    }
    if len(providers) == 1:
        aggregate["agent_provider"] = next(iter(providers))
    if len(models) == 1:
        aggregate["agent_model"] = next(iter(models))
    if latencies:
        aggregate["agent_latency_sec"] = sum(latencies)
    if costs:
        aggregate["agent_estimated_cost_usd"] = sum(costs)
    if contract_repairs:
        aggregate["contract_repairs"] = contract_repairs
    if checkpoint_write_errors:
        aggregate["checkpoint_write_errors"] = checkpoint_write_errors
    if fallback_reasons:
        aggregate["fallback"] = "deterministic_batch_clustering"
        aggregate["fallback_reasons"] = fallback_reasons
    return aggregate


def _validated_agent_clusters(
    result: Any,
    *,
    items: tuple[MarketEvidenceItem, ...],
    agent: CreativeAgent,
) -> tuple[tuple[TopicCluster, ...], tuple[str, ...], dict[str, Any]]:
    intent = validated_intent(result, role="market_researcher", required_keys=("clusters",))
    try:
        parsed = MarketResearcherIntentOutput.model_validate(intent)
    except ValueError as exc:
        raise AgentContractError(f"market_researcher schema validation failed: {exc}") from exc
    item_by_id = {item.record_id: item for item in items}
    all_ids = set(item_by_id)
    assigned: set[str] = set()
    clusters: list[TopicCluster] = []
    contract_repairs: list[str] = []
    source_counts = Counter(
        record_id for cluster in parsed.clusters for record_id in set(cluster.source_record_ids)
    )
    ambiguous_source_ids = {record_id for record_id, count in source_counts.items() if count > 1}
    if ambiguous_source_ids:
        contract_repairs.append("multi_cluster_source_ids_unclustered")
    for index, raw in enumerate(parsed.clusters, start=1):
        deduplicated_source_ids = tuple(dict.fromkeys(raw.source_record_ids))
        source_ids = tuple(
            record_id
            for record_id in deduplicated_source_ids
            if record_id not in ambiguous_source_ids
        )
        counter_ids = tuple(dict.fromkeys(raw.counter_evidence_record_ids))
        if len(deduplicated_source_ids) != len(raw.source_record_ids):
            contract_repairs.append(f"cluster_{index}:duplicate_source_ids_removed")
        if len(counter_ids) != len(raw.counter_evidence_record_ids):
            contract_repairs.append(f"cluster_{index}:duplicate_counter_ids_removed")
        unknown = (set(deduplicated_source_ids) | set(counter_ids)) - all_ids
        if unknown:
            raise TopicClusteringError(
                f"agent cluster {index} references unknown record IDs: {', '.join(sorted(unknown))}"
            )
        overlap = set(source_ids) & set(counter_ids)
        if overlap:
            counter_ids = tuple(record_id for record_id in counter_ids if record_id not in overlap)
            contract_repairs.append(f"cluster_{index}:support_counter_overlap_removed")
        audience_phrases: list[str] = []
        for phrase in raw.audience_phrases:
            try:
                _validate_audience_phrases((phrase,), source_ids, item_by_id=item_by_id)
            except TopicClusteringError:
                contract_repairs.append(f"cluster_{index}:invalid_audience_phrase_removed")
            else:
                audience_phrases.append(phrase)
        if not source_ids:
            contract_repairs.append(f"cluster_{index}:empty_cluster_removed")
            continue
        assigned.update(source_ids)
        clusters.append(
            _cluster(
                label=raw.label,
                summary=raw.summary,
                source_record_ids=source_ids,
                counter_evidence_record_ids=counter_ids,
                audience_phrases=tuple(audience_phrases),
                item_by_id=item_by_id,
                interpretation_source="market_researcher_agent",
            )
        )
    # Unclustered IDs are source-owned and can be derived exactly; the model
    # only decides cluster membership.
    unclustered = tuple(sorted(all_ids - assigned))
    return (
        tuple(clusters),
        unclustered,
        {
            **agent_trace_metadata(result, role="market_researcher", source=agent.name),
            "status": "accepted",
            "agent_attempts": 1,
            "contract_repairs": tuple(dict.fromkeys(contract_repairs)),
        },
    )


def _cluster_concentration_warnings(
    clusters: tuple[TopicCluster, ...],
    *,
    items: tuple[MarketEvidenceItem, ...],
) -> tuple[str, ...]:
    item_by_id = {item.record_id: item for item in items}
    warnings: list[str] = []
    for cluster in clusters:
        size = max(1, len(cluster.source_record_ids))
        channel_counts = Counter(
            item_by_id[record_id].channel_id
            for record_id in cluster.source_record_ids
            if record_id in item_by_id
        )
        query_counts = Counter(
            query_id
            for record_id in cluster.source_record_ids
            if record_id in item_by_id
            for query_id in item_by_id[record_id].query_ids
        )
        if channel_counts and max(channel_counts.values()) / size > 0.5:
            warnings.append(f"{cluster.cluster_id} is dominated by one source channel.")
        if query_counts and max(query_counts.values()) / size > 0.6:
            warnings.append(f"{cluster.cluster_id} is dominated by one search query.")
    return tuple(warnings)


def _stratified_sample(
    items: tuple[MarketEvidenceItem, ...],
    *,
    limit: int,
    generated_at: str,
    horizon_days: int,
) -> tuple[tuple[MarketEvidenceItem, ...], tuple[str, ...]]:
    """Sample fairly across queries, formats, time bands, and source channels."""

    generated = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
    groups: dict[tuple[str, str, int], list[MarketEvidenceItem]] = {}
    band_width = max(1.0, horizon_days / 3)
    for item in items:
        published = datetime.fromisoformat(item.published_at.replace("Z", "+00:00"))
        if published.tzinfo is None:
            published = published.replace(tzinfo=timezone.utc)
        age_days = max(0.0, (generated - published).total_seconds() / 86_400)
        age_band = min(2, int(age_days / band_width))
        query_ids = item.query_ids or ("unmapped-query",)
        for query_id in query_ids:
            groups.setdefault((query_id, item.content_format, age_band), []).append(item)
    for values in groups.values():
        values.sort(key=lambda item: (item.channel_id, item.published_at, item.record_id))
    selected: list[MarketEvidenceItem] = []
    selected_ids: set[str] = set()
    channel_counts: Counter[str] = Counter()
    keys = sorted(groups)
    while len(selected) < min(limit, len(items)):
        added = False
        for key in keys:
            candidates = [item for item in groups[key] if item.record_id not in selected_ids]
            if not candidates:
                continue
            item = min(
                candidates,
                key=lambda value: (
                    channel_counts[value.channel_id],
                    value.channel_id,
                    value.published_at,
                    value.record_id,
                ),
            )
            selected.append(item)
            selected_ids.add(item.record_id)
            channel_counts[item.channel_id] += 1
            added = True
            if len(selected) >= limit:
                break
        if not added:
            break
    omitted = tuple(item.record_id for item in items if item.record_id not in selected_ids)
    return tuple(selected), omitted


def _deterministic_clusters(items: tuple[MarketEvidenceItem, ...]) -> tuple[TopicCluster, ...]:
    if not items:
        return ()
    token_sets = {item.record_id: _tokens(item.title) for item in items}
    parent = {item.record_id: item.record_id for item in items}

    def find(value: str) -> str:
        while parent[value] != value:
            parent[value] = parent[parent[value]]
            value = parent[value]
        return value

    def union(left: str, right: str) -> None:
        left_root = find(left)
        right_root = find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    for index, left in enumerate(items):
        for right in items[index + 1 :]:
            left_tokens = token_sets[left.record_id]
            right_tokens = token_sets[right.record_id]
            overlap = left_tokens & right_tokens
            union_size = len(left_tokens | right_tokens)
            if len(overlap) >= 2 or (overlap and union_size and len(overlap) / union_size >= 0.34):
                union(left.record_id, right.record_id)

    grouped: dict[str, list[MarketEvidenceItem]] = {}
    for item in items:
        grouped.setdefault(find(item.record_id), []).append(item)
    item_by_id = {item.record_id: item for item in items}
    clusters: list[TopicCluster] = []
    for group in grouped.values():
        frequencies = Counter(token for item in group for token in token_sets[item.record_id])
        label_tokens = tuple(token for token, _count in frequencies.most_common(3))
        label = " ".join(label_tokens).strip() or group[0].title
        clusters.append(
            _cluster(
                label=label,
                summary=f"Public records grouped by overlapping title language around {label}.",
                source_record_ids=tuple(item.record_id for item in group),
                counter_evidence_record_ids=(),
                audience_phrases=(),
                item_by_id=item_by_id,
                interpretation_source="deterministic",
            )
        )
    return tuple(clusters)


def _cluster(
    *,
    label: str,
    summary: str,
    source_record_ids: tuple[str, ...],
    counter_evidence_record_ids: tuple[str, ...],
    audience_phrases: tuple[str, ...],
    item_by_id: dict[str, MarketEvidenceItem],
    interpretation_source: ClusterInterpretationSource,
) -> TopicCluster:
    source_items = tuple(item_by_id[item_id] for item_id in source_record_ids)
    material = "|".join((label.casefold(), *sorted(source_record_ids)))
    return TopicCluster(
        cluster_id="topic-cluster-" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:16],
        label=" ".join(label.split()).strip(),
        summary=" ".join(summary.split()).strip(),
        source_record_ids=source_record_ids,
        counter_evidence_record_ids=counter_evidence_record_ids,
        query_ids=tuple(dict.fromkeys(query for item in source_items for query in item.query_ids)),
        channel_ids=tuple(dict.fromkeys(item.channel_id for item in source_items)),
        content_formats=tuple(dict.fromkeys(item.content_format for item in source_items)),
        audience_phrases=audience_phrases,
        interpretation_source=interpretation_source,
    )


def _evidence_item(
    record: PublicVideoRecord,
    *,
    query_ids: tuple[str, ...],
    query_formats: dict[str, str],
) -> MarketEvidenceItem:
    return MarketEvidenceItem(
        record_id=record.record_id,
        video_id=record.video_id,
        channel_id=record.channel_id,
        title=record.title,
        description=record.description,
        published_at=record.published_at,
        source_url=record.source_url,
        query_ids=query_ids,
        content_format=_content_format(record, query_ids=query_ids, query_formats=query_formats),
    )


def _content_format(
    record: PublicVideoRecord,
    *,
    query_ids: tuple[str, ...],
    query_formats: dict[str, str],
) -> MarketContentFormat:
    requested_formats = {query_formats.get(query_id) for query_id in query_ids}
    if (
        record.has_live_streaming_details
        or record.live_broadcast_content in {"live", "upcoming"}
        or "live" in requested_formats
    ):
        return "live"
    duration = _duration_seconds(record.duration)
    if "shorts" in requested_formats or (duration is not None and duration < 240):
        return "short_duration_candidate"
    if duration is not None and duration >= 240:
        return "long_form"
    return "unknown"


def _duration_seconds(value: str | None) -> float | None:
    if not value or not value.startswith("P"):
        return None
    match = re.fullmatch(
        r"P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>[\d.]+)S)?)?",
        value,
    )
    if match is None:
        return None
    return (
        float(match.group("days") or 0) * 86_400
        + float(match.group("hours") or 0) * 3_600
        + float(match.group("minutes") or 0) * 60
        + float(match.group("seconds") or 0)
    )


def _query_ids_by_video(mapping: dict[str, tuple[str, ...]]) -> dict[str, tuple[str, ...]]:
    result: dict[str, list[str]] = {}
    for query_id, video_ids in mapping.items():
        for video_id in video_ids:
            result.setdefault(video_id, []).append(query_id)
    return {video_id: tuple(dict.fromkeys(values)) for video_id, values in result.items()}


def _tokens(value: str) -> set[str]:
    return {token for token in _TOKEN_RE.findall(value.casefold()) if token not in _STOPWORDS}


def _validate_audience_phrases(
    phrases: list[str],
    source_ids: tuple[str, ...],
    *,
    item_by_id: dict[str, MarketEvidenceItem],
) -> None:
    source_texts = tuple(
        f"{item_by_id[item_id].title}\n{item_by_id[item_id].description}".casefold()
        for item_id in source_ids
    )
    for phrase in phrases:
        normalized = " ".join(phrase.split()).strip()
        if not normalized or len(normalized) > 120:
            raise TopicClusteringError("agent audience phrases must contain 1 to 120 characters")
        if not any(normalized.casefold() in source_text for source_text in source_texts):
            raise TopicClusteringError(
                f"agent audience phrase is not present in supporting source text: {normalized!r}"
            )


def _agent_record(item: MarketEvidenceItem) -> dict[str, Any]:
    return {
        "record_id": item.record_id,
        "title": item.title[:300],
        "description": item.description[:600],
        "channel_id": item.channel_id,
        "published_at": item.published_at,
        "content_format": item.content_format,
        "query_ids": item.query_ids,
    }


def _timestamp(value: str) -> str:
    if not value.strip():
        return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    candidate = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise TopicClusteringError("generated_at must be an ISO 8601 timestamp") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _market_creative_brief(profile: MarketProfile, role_direction: str | None = None):
    return build_agent_creative_brief(
        role="market_researcher",
        channel={
            "channel_id": profile.channel_id,
            "promise": profile.niche,
            "target_audience": profile.audience,
            "content_pillars": profile.seed_topics,
            "exclusions": profile.exclusions,
            "evidence_principles": profile.objectives,
        },
        channel_role_direction=role_direction,
        provenance={"source": "market_profile"},
    )
