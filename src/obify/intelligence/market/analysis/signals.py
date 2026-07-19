from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Callable

from obify.domain.market_catalog import MarketEvidenceCatalog
from obify.domain.market_evidence import MarketEvidenceItem, MarketEvidenceMap, TopicCluster
from obify.domain.market_intelligence import (
    DerivedMetricsApproval,
    MarketAnalysisAccess,
    MarketProfile,
    PublicVideoRecord,
)
from obify.domain.market_signals import (
    MarketMetricFamily,
    MarketSignal,
    MarketSignalSet,
)
from obify.intelligence.market.operations.compliance import require_approved_market_analysis


ANALYSIS_VERSION = "approved-market-signals-v1"
FORMULA_VERSION = "1.0.0"
MAX_APPROVED_STATISTICAL_RETENTION_DAYS = 1_095
SUPPORTED_MARKET_METRIC_FAMILIES: tuple[MarketMetricFamily, ...] = (
    "market_interest",
    "breakout",
    "persistence",
    "saturation",
    "whitespace",
    "evidence_confidence",
)


class MarketSignalError(ValueError):
    """Raised when approved market diagnostics cannot be produced safely."""


@dataclass(frozen=True)
class _MetricResult:
    value: float | None
    interpretation: str
    inputs: dict[str, object]
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class _SignalContext:
    cluster: TopicCluster
    evidence_map: MarketEvidenceMap
    catalog: MarketEvidenceCatalog
    profile: MarketProfile
    generated: datetime
    item_by_id: dict[str, MarketEvidenceItem]
    video_by_id: dict[str, PublicVideoRecord]

    @property
    def items(self) -> tuple[MarketEvidenceItem, ...]:
        return tuple(self.item_by_id[record_id] for record_id in self.cluster.source_record_ids)

    @property
    def videos(self) -> tuple[PublicVideoRecord, ...]:
        return tuple(self.video_by_id[record_id] for record_id in self.cluster.source_record_ids)


MetricFormula = Callable[[_SignalContext], _MetricResult]


def build_market_signal_set(
    catalog: MarketEvidenceCatalog,
    evidence_map: MarketEvidenceMap,
    *,
    profile: MarketProfile,
    access: MarketAnalysisAccess,
    metric_families: tuple[str, ...] = (),
    generated_at: str = "",
) -> MarketSignalSet:
    """Calculate deterministic diagnostics only under a matching active approval."""

    generated = _timestamp(generated_at)
    approval = _validate_analysis_boundary(
        catalog,
        evidence_map,
        profile=profile,
        access=access,
        generated=generated,
    )
    families, warnings = _metric_families(metric_families, approval=approval)
    missing_collection_approval = tuple(
        family for family in families if family not in catalog.approved_metric_families
    )
    if missing_collection_approval:
        raise MarketSignalError(
            "The source catalog was not collected with approval for metric family "
            + ", ".join(repr(value) for value in missing_collection_approval)
            + "; run a fresh market scan."
        )
    item_by_id = {item.record_id: item for item in evidence_map.evidence_items}
    video_by_id = {video.record_id: video for video in catalog.videos}
    missing_records = set(item_by_id) - set(video_by_id)
    if missing_records:
        raise MarketSignalError(
            "Evidence map references records missing from its source catalog: "
            + ", ".join(sorted(missing_records))
        )
    source_expires = min(_timestamp(catalog.expires_at), _timestamp(evidence_map.expires_at))
    delete_by = generated + timedelta(days=approval.statistical_retention_days)
    expires = min(source_expires, delete_by)
    signals: list[MarketSignal] = []
    formulas = _formulas()
    for cluster in evidence_map.clusters:
        context = _SignalContext(
            cluster=cluster,
            evidence_map=evidence_map,
            catalog=catalog,
            profile=profile,
            generated=generated,
            item_by_id=item_by_id,
            video_by_id=video_by_id,
        )
        for family in families:
            require_approved_market_analysis(access, metric_family=family)
            result = formulas[family](context)
            signal_material = json.dumps(
                {
                    "cluster_id": cluster.cluster_id,
                    "metric_family": family,
                    "formula_version": FORMULA_VERSION,
                    "value": result.value,
                    "inputs": result.inputs,
                    "source_record_ids": cluster.source_record_ids,
                    "approval_id": approval.approval_id,
                    "api_project_id": approval.api_project_id,
                    "policy_version": approval.policy_version,
                    "generated_at": _iso(generated),
                },
                sort_keys=True,
                separators=(",", ":"),
            )
            signals.append(
                MarketSignal(
                    signal_id="market-signal-"
                    + hashlib.sha256(signal_material.encode("utf-8")).hexdigest()[:16],
                    cluster_id=cluster.cluster_id,
                    metric_family=family,
                    status="available" if result.value is not None else "insufficient_evidence",
                    value=_rounded(result.value),
                    unit="index_0_1",
                    interpretation=result.interpretation,
                    formula_id=f"obify.{family}",
                    formula_version=FORMULA_VERSION,
                    source_record_ids=cluster.source_record_ids,
                    counter_evidence_record_ids=cluster.counter_evidence_record_ids,
                    inputs=result.inputs,
                    warnings=result.warnings,
                    generated_at=_iso(generated),
                    expires_at=_iso(expires),
                    delete_by=_iso(delete_by),
                    youtube_derived_metrics_approval_id=approval.approval_id,
                    youtube_api_project_id=approval.api_project_id,
                    youtube_policy_version=approval.policy_version,
                )
            )
    set_material = json.dumps(
        {
            "scan_id": catalog.scan_id,
            "evidence_map_id": evidence_map.evidence_map_id,
            "analysis_version": ANALYSIS_VERSION,
            "families": families,
            "signal_ids": tuple(signal.signal_id for signal in signals),
            "approval_id": approval.approval_id,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return MarketSignalSet(
        signal_set_id="market-signal-set-"
        + hashlib.sha256(set_material.encode("utf-8")).hexdigest()[:16],
        channel_id=catalog.channel_id,
        scan_id=catalog.scan_id,
        evidence_map_id=evidence_map.evidence_map_id,
        metric_families=families,
        signals=tuple(signals),
        generated_at=_iso(generated),
        expires_at=_iso(expires),
        delete_by=_iso(delete_by),
        analysis_version=ANALYSIS_VERSION,
        youtube_derived_metrics_approval_id=approval.approval_id,
        youtube_api_project_id=approval.api_project_id,
        youtube_policy_version=approval.policy_version,
        warnings=warnings,
        metadata={
            "disclosure": "Obify-derived diagnostics; not YouTube metrics.",
            "source_metadata_expires_at": _iso(source_expires),
            "statistical_retention_days": approval.statistical_retention_days,
            "recommendation_behavior_changed": False,
        },
    )


def _validate_analysis_boundary(
    catalog: MarketEvidenceCatalog,
    evidence_map: MarketEvidenceMap,
    *,
    profile: MarketProfile,
    access: MarketAnalysisAccess,
    generated: datetime,
) -> DerivedMetricsApproval:
    if catalog.channel_id != profile.channel_id or evidence_map.channel_id != profile.channel_id:
        raise MarketSignalError("Catalog, evidence map, and market profile channels must match.")
    if evidence_map.scan_id != catalog.scan_id:
        raise MarketSignalError("Evidence map and catalog must come from the same market scan.")
    if catalog.analysis_mode != "approved_analytics":
        raise MarketSignalError(
            "The source catalog was not collected in approved analytics mode; run a fresh market scan."
        )
    if (
        _timestamp(catalog.expires_at) <= generated
        or _timestamp(evidence_map.expires_at) <= generated
    ):
        raise MarketSignalError("Approved market signals require fresh source evidence.")
    approval = access.approval
    if access.mode != "approved_analytics" or approval is None:
        require_approved_market_analysis(access, metric_family="market_interest")
        raise AssertionError("unreachable")
    if approval.statistical_retention_days > MAX_APPROVED_STATISTICAL_RETENTION_DAYS:
        raise MarketSignalError(
            "Approved statistical retention cannot exceed 1095 days (36 months)."
        )
    if catalog.youtube_derived_metrics_approval_id != approval.approval_id:
        raise MarketSignalError(
            "The catalog approval ID does not match the active approval; run a fresh market scan."
        )
    if catalog.youtube_api_project_id != approval.api_project_id:
        raise MarketSignalError(
            "The catalog API project does not match the active approval; run a fresh market scan."
        )
    if catalog.youtube_policy_version != approval.policy_version:
        raise MarketSignalError(
            "The catalog policy version does not match the active approval; run a fresh market scan."
        )
    return approval


def _metric_families(
    requested: tuple[str, ...],
    *,
    approval: DerivedMetricsApproval,
) -> tuple[tuple[MarketMetricFamily, ...], tuple[str, ...]]:
    unknown = sorted(set(requested) - set(SUPPORTED_MARKET_METRIC_FAMILIES))
    if unknown:
        raise MarketSignalError("Unsupported market metric family: " + ", ".join(unknown))
    values = requested or tuple(
        family
        for family in SUPPORTED_MARKET_METRIC_FAMILIES
        if family in approval.approved_metric_families
    )
    values = tuple(dict.fromkeys(values))
    if not values:
        raise MarketSignalError(
            "The active approval does not permit any Phase 24 market metric family."
        )
    unapproved = tuple(
        family for family in values if family not in approval.approved_metric_families
    )
    if unapproved:
        raise MarketSignalError(
            f"Approval {approval.approval_id} does not permit metric family "
            + ", ".join(repr(value) for value in unapproved)
            + "."
        )
    ignored = tuple(
        family
        for family in approval.approved_metric_families
        if family not in SUPPORTED_MARKET_METRIC_FAMILIES
    )
    warnings = (
        ("Approval includes unsupported future metric families: " + ", ".join(ignored),)
        if ignored
        else ()
    )
    return values, warnings


def _formulas() -> dict[MarketMetricFamily, MetricFormula]:
    return {
        "market_interest": _market_interest,
        "breakout": _breakout,
        "persistence": _persistence,
        "saturation": _saturation,
        "whitespace": _whitespace,
        "evidence_confidence": _evidence_confidence,
    }


def _market_interest(context: _SignalContext) -> _MetricResult:
    ranks, cohort_sizes = _format_relative_view_rate_ranks(context, minimum_cohort=3)
    if len(ranks) < 2:
        return _insufficient(
            "At least two supporting records with public view counts are required.",
            available_records=len(ranks),
            required_records=2,
        )
    value = median(ranks)
    return _MetricResult(
        value=value,
        interpretation=(
            "Median format-relative public view-rate percentile for supporting records."
        ),
        inputs={
            "available_records": len(ranks),
            "format_cohort_sizes": cohort_sizes,
            "median_percentile": _rounded(value),
        },
    )


def _breakout(context: _SignalContext) -> _MetricResult:
    ranks, cohort_sizes = _format_relative_view_rate_ranks(context, minimum_cohort=5)
    if len(ranks) < 2:
        return _insufficient(
            "Breakout requires two supporting records with format cohorts of at least five.",
            available_records=len(ranks),
            required_records=2,
            minimum_cohort_size=5,
        )
    breakout_records = sum(rank >= 0.9 for rank in ranks)
    value = breakout_records / len(ranks)
    return _MetricResult(
        value=value,
        interpretation=(
            "Share of supporting records at or above the 90th percentile of their "
            "format-relative public view-rate cohort."
        ),
        inputs={
            "available_records": len(ranks),
            "breakout_records": breakout_records,
            "threshold_percentile": 0.9,
            "format_cohort_sizes": cohort_sizes,
        },
    )


def _persistence(context: _SignalContext) -> _MetricResult:
    if len(context.items) < 2:
        return _insufficient(
            "Persistence requires at least two supporting records.",
            available_records=len(context.items),
            required_records=2,
        )
    window = max(1.0, context.profile.horizon_days / 3)
    bins = {
        min(2, int(_age_days(item.published_at, context.generated) / window))
        for item in context.items
    }
    value = len(bins) / 3
    return _MetricResult(
        value=value,
        interpretation="Share of the profile horizon's three time bands containing evidence.",
        inputs={
            "horizon_days": context.profile.horizon_days,
            "time_bands_with_evidence": len(bins),
            "time_band_count": 3,
        },
    )


def _saturation(context: _SignalContext) -> _MetricResult:
    clustered_records = sum(
        len(cluster.source_record_ids) for cluster in context.evidence_map.clusters
    )
    all_queries = {
        query_id for cluster in context.evidence_map.clusters for query_id in cluster.query_ids
    }
    if not clustered_records or not all_queries:
        return _insufficient(
            "Saturation requires clustered records and query coverage.",
            clustered_records=clustered_records,
            query_count=len(all_queries),
        )
    record_share = len(context.cluster.source_record_ids) / clustered_records
    query_share = len(context.cluster.query_ids) / len(all_queries)
    value = (record_share + query_share) / 2
    return _MetricResult(
        value=value,
        interpretation="Mean share of current clustered records and query coverage.",
        inputs={
            "cluster_records": len(context.cluster.source_record_ids),
            "all_clustered_records": clustered_records,
            "cluster_queries": len(context.cluster.query_ids),
            "all_queries": len(all_queries),
            "record_share": _rounded(record_share),
            "query_share": _rounded(query_share),
        },
    )


def _whitespace(context: _SignalContext) -> _MetricResult:
    phrases = tuple(dict.fromkeys(phrase.casefold() for phrase in context.cluster.audience_phrases))
    if not phrases:
        return _insufficient(
            "Whitespace requires exact audience phrases linked to supporting records.",
            audience_phrase_count=0,
        )
    title_text = "\n".join(item.title for item in context.items).casefold()
    absent = sum(phrase not in title_text for phrase in phrases)
    phrase_gap = absent / len(phrases)
    counter_breadth = min(1.0, len(context.cluster.counter_evidence_record_ids) / 3)
    value = 0.75 * phrase_gap + 0.25 * counter_breadth
    return _MetricResult(
        value=value,
        interpretation=(
            "Exact source-language gap between supporting descriptions and current titles, "
            "tempered by counter-evidence breadth."
        ),
        inputs={
            "audience_phrase_count": len(phrases),
            "phrases_absent_from_titles": absent,
            "phrase_gap": _rounded(phrase_gap),
            "counter_evidence_records": len(context.cluster.counter_evidence_record_ids),
            "counter_breadth": _rounded(counter_breadth),
        },
    )


def _evidence_confidence(context: _SignalContext) -> _MetricResult:
    source_count = len(context.cluster.source_record_ids)
    query_count = len(context.cluster.query_ids)
    channel_count = len(context.cluster.channel_ids)
    if not source_count:
        return _insufficient("Evidence confidence requires supporting records.")
    support_breadth = min(1.0, source_count / 5)
    query_breadth = min(1.0, query_count / 3)
    channel_breadth = min(1.0, channel_count / 3)
    freshness = (
        sum(
            max(
                0.0,
                1.0
                - _age_days(item.published_at, context.generated) / context.profile.horizon_days,
            )
            for item in context.items
        )
        / source_count
    )
    value = (support_breadth + query_breadth + channel_breadth + freshness) / 4
    caps: list[str] = []
    if source_count < 3 or channel_count < 2:
        value = min(value, 0.49)
        caps.append("source_or_channel_concentration_cap_0.49")
    elif query_count < 2:
        value = min(value, 0.69)
        caps.append("query_concentration_cap_0.69")
    return _MetricResult(
        value=value,
        interpretation=(
            "Conservative mean of source, query, channel, and freshness breadth with "
            "hard concentration caps."
        ),
        inputs={
            "source_count": source_count,
            "query_count": query_count,
            "channel_count": channel_count,
            "support_breadth": _rounded(support_breadth),
            "query_breadth": _rounded(query_breadth),
            "channel_breadth": _rounded(channel_breadth),
            "freshness": _rounded(freshness),
            "caps_applied": list(caps),
        },
        warnings=(("Evidence concentration capped this diagnostic.",) if caps else ()),
    )


def _format_relative_view_rate_ranks(
    context: _SignalContext,
    *,
    minimum_cohort: int = 1,
) -> tuple[list[float], dict[str, int]]:
    rates_by_format: dict[str, list[float]] = {}
    for item in context.evidence_map.evidence_items:
        video = context.video_by_id.get(item.record_id)
        rate = _view_rate(video, generated=context.generated) if video else None
        if rate is not None:
            rates_by_format.setdefault(item.content_format, []).append(rate)
    ranks: list[float] = []
    cohort_sizes: dict[str, int] = {}
    for item in context.items:
        video = context.video_by_id[item.record_id]
        rate = _view_rate(video, generated=context.generated)
        cohort = rates_by_format.get(item.content_format, [])
        cohort_sizes[item.content_format] = len(cohort)
        if rate is None or len(cohort) < minimum_cohort:
            continue
        lower = sum(value < rate for value in cohort)
        equal = sum(value == rate for value in cohort)
        ranks.append((lower + 0.5 * equal) / len(cohort))
    return ranks, cohort_sizes


def _view_rate(video: PublicVideoRecord, *, generated: datetime) -> float | None:
    views = video.statistics.get("viewCount")
    if views is None or views < 0:
        return None
    age = max(1.0, _age_days(video.published_at, generated))
    return math.log1p(views / age)


def _age_days(value: str, generated: datetime) -> float:
    published = _timestamp(value)
    return max(0.0, (generated - published).total_seconds() / 86_400)


def _insufficient(reason: str, **inputs: object) -> _MetricResult:
    return _MetricResult(
        value=None,
        interpretation=reason,
        inputs=inputs,
        warnings=(reason,),
    )


def _rounded(value: float | None) -> float | None:
    return round(value, 6) if value is not None else None


def _timestamp(value: str) -> datetime:
    if not value.strip():
        return datetime.now(timezone.utc)
    candidate = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError as exc:
        raise MarketSignalError("timestamps must use ISO 8601") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
