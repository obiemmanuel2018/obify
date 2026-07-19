from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass

from obify.domain.market_intelligence import MarketAnalysisAccess, MarketProfile, MarketQuery


@dataclass(frozen=True)
class QueryQuotaPlan:
    """Request-count estimate only; Phase 22 owns live quota accounting."""

    search_requests: int
    search_request_limit: int
    data_request_limit: int
    video_list_requests: int
    channel_list_requests: int
    tracked_channel_requests: int
    estimated_total_requests: int
    within_search_limit: bool
    within_data_limit: bool


@dataclass(frozen=True)
class MarketResearchPlan:
    channel_id: str
    profile_source_path: str
    profile_source_sha256: str
    analysis_mode: str
    analysis_reason: str
    public_api_key_configured: bool
    public_record_ttl_days: int
    queries: tuple[MarketQuery, ...]
    quota: QueryQuotaPlan
    warnings: tuple[str, ...]
    live_requests_enabled: bool = False
    youtube_derived_metrics_approval_id: str | None = None
    youtube_api_project_id: str | None = None
    youtube_policy_version: str | None = None
    approved_metric_families: tuple[str, ...] = ()


def build_market_research_plan(
    profile: MarketProfile,
    *,
    profile_source_path: str,
    profile_source_sha256: str,
    access: MarketAnalysisAccess,
    public_api_key_configured: bool,
    public_record_ttl_days: int,
    search_request_limit: int,
    max_results_per_query: int,
    max_pages_per_query: int = 1,
    data_request_limit: int = 1_000,
) -> MarketResearchPlan:
    """Build a deterministic, zero-network plan for future market collection."""

    queries, truncated = _queries(profile)
    search_requests = len(queries) * max_pages_per_query
    estimated_results = search_requests * max_results_per_query
    video_list_requests = math.ceil(estimated_results / 50) if estimated_results else 0
    channel_list_requests = math.ceil(estimated_results / 50) if estimated_results else 0
    collection_channel_ids = tuple(
        dict.fromkeys(
            (
                *profile.tracked_channel_ids,
                *((profile.own_channel_id,) if profile.own_channel_id is not None else ()),
            )
        )
    )
    tracked_channel_requests = len(collection_channel_ids) * 2
    data_requests = video_list_requests + channel_list_requests + tracked_channel_requests
    quota = QueryQuotaPlan(
        search_requests=search_requests,
        search_request_limit=search_request_limit,
        data_request_limit=data_request_limit,
        video_list_requests=video_list_requests,
        channel_list_requests=channel_list_requests,
        tracked_channel_requests=tracked_channel_requests,
        estimated_total_requests=search_requests + data_requests,
        within_search_limit=search_requests <= search_request_limit,
        within_data_limit=data_requests <= data_request_limit,
    )
    warnings: list[str] = []
    effective_record_ttl_days = public_record_ttl_days
    if access.mode == "approved_analytics" and access.approval is not None:
        effective_record_ttl_days = min(
            public_record_ttl_days,
            access.approval.metadata_refresh_days,
        )
        if effective_record_ttl_days < public_record_ttl_days:
            warnings.append("Public record TTL was reduced to the approval metadata refresh limit.")
    if not public_api_key_configured:
        warnings.append(
            "YouTube public API key is not configured; live market scans are unavailable."
        )
    if truncated:
        warnings.append(
            f"Query candidates were capped by market profile max_queries={profile.max_queries}."
        )
    if not quota.within_search_limit:
        warnings.append(
            f"Planned search requests exceed the configured limit of {search_request_limit}."
        )
    if not quota.within_data_limit:
        warnings.append(
            f"Planned data requests exceed the configured limit of {data_request_limit}."
        )
    if access.mode == "catalog":
        warnings.append(
            "Catalog mode forbids custom public-data-derived market scores and comparisons."
        )
    if not profile.objectives:
        warnings.append(
            "No market objectives are configured; later agent synthesis will be less focused."
        )
    return MarketResearchPlan(
        channel_id=profile.channel_id,
        profile_source_path=profile_source_path,
        profile_source_sha256=profile_source_sha256,
        analysis_mode=access.mode,
        analysis_reason=access.reason,
        public_api_key_configured=public_api_key_configured,
        public_record_ttl_days=effective_record_ttl_days,
        queries=queries,
        quota=quota,
        warnings=tuple(warnings),
        youtube_derived_metrics_approval_id=(
            access.approval.approval_id
            if access.mode == "approved_analytics" and access.approval
            else None
        ),
        youtube_api_project_id=(
            access.approval.api_project_id
            if access.mode == "approved_analytics" and access.approval
            else None
        ),
        youtube_policy_version=(
            access.approval.policy_version
            if access.mode == "approved_analytics" and access.approval
            else None
        ),
        approved_metric_families=(
            access.approval.approved_metric_families
            if access.mode == "approved_analytics" and access.approval
            else ()
        ),
    )


def _queries(profile: MarketProfile) -> tuple[tuple[MarketQuery, ...], bool]:
    regions: tuple[str | None, ...] = profile.regions or (None,)
    candidates: list[tuple[str, str, str]] = []
    candidates.extend(
        (topic, "seed_topic", f"Configured topic seed for {profile.niche}.")
        for topic in profile.seed_topics
    )
    candidates.extend(
        (query, "seed_query", "Explicit creator-supplied market query.")
        for query in profile.seed_queries
    )

    queries: list[MarketQuery] = []
    seen: set[tuple[str, str | None, str]] = set()
    for text, intent, rationale in candidates:
        for content_format in profile.formats:
            for region in regions:
                key = (text.casefold(), region, content_format)
                if key in seen:
                    continue
                if len(queries) >= profile.max_queries:
                    return tuple(queries), True
                seen.add(key)
                query_key = "|".join(
                    (profile.channel_id, text.casefold(), region or "global", content_format)
                )
                query_id = (
                    "market-query-" + hashlib.sha256(query_key.encode("utf-8")).hexdigest()[:16]
                )
                queries.append(
                    MarketQuery(
                        query_id=query_id,
                        text=text,
                        intent=intent,
                        rationale=rationale,
                        language=profile.language,
                        region=region,
                        content_format=content_format,
                        horizon_days=profile.horizon_days,
                    )
                )
    return tuple(queries), False
