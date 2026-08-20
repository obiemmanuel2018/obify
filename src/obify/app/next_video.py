from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from typing import Callable

from obify.agents import CreativeAgent
from obify.agents.runtime import DEFAULT_AGENT_TIMEOUT_SEC
from obify.app.owner_analytics import OwnerAutoSyncResult, auto_sync_owner_analytics
from obify.app.projects import agent_prompt_override
from obify.app.settings import Settings
from obify.domain import NextVideoQueue
from obify.domain.market_evidence import MarketEvidenceMap

from obify.domain.opportunity_preview import OpportunityPreview
from obify.intelligence.channel.channel_memory import ChannelMemory, load_channel_memory
from obify.intelligence.channel.performance import load_performance_snapshots
from obify.intelligence.market import (
    MarketEvidenceBatchCache,
    OPPORTUNITY_PREVIEW_VERSION,
    OpportunityPreviewOptions,
    TopicClusteringOptions,
    build_market_evidence_map,
    build_market_research_plan,
    build_market_signal_set,
    build_opportunity_previews,
    load_market_evidence_map,
    load_market_profile,
    eligible_opportunity_preview_candidates,
    load_market_signal_set,
    resolve_market_analysis_access,
    write_market_evidence_map,
    write_market_signal_set,
)
from obify.intelligence.market.collection.scan import (
    MarketScanOptions,
    scan_public_youtube_market,
)
from obify.intelligence.market.collection.store import load_fresh_market_catalog

from obify.intelligence.strategy.opportunity_preview_store import (
    load_opportunity_previews,
    write_opportunity_previews,
)
from obify.intelligence.strategy.opportunity_scoring import configured_opportunity_weights
from obify.intelligence.strategy.owner_performance import OWNER_PERFORMANCE_MIN_VIDEOS
from obify.intelligence.strategy.recommendation_service import build_channel_recommendations
from obify.intelligence.strategy.recommendations import RecommendationOptions
from obify.intelligence.youtube import PublicYouTubeApiError, build_public_youtube_api
from obify.intelligence.youtube.owner import load_latest_owner_geography
from obify.storage import ChannelRef


class NextVideoError(RuntimeError):
    """Raised when the creator-facing intelligence run cannot continue safely."""


class NextVideoSetupRequired(NextVideoError):
    """Raised when creator setup must be completed before analysis."""


ProgressCallback = Callable[[str, str], None]


@dataclass(frozen=True)
class NextVideoOptions:
    refresh: bool = False
    limit: int = 3
    pool_size: int = 3
    generated_at: str = ""
    max_records: int = 60
    market_agent_batch_size: int = 5
    market_agent_max_attempts: int = 1
    agent_fallback: str = "block"
    agent_timeout_sec: float = DEFAULT_AGENT_TIMEOUT_SEC


@dataclass(frozen=True)
class CreatorRecommendation:
    number: int
    opportunity_id: str
    topic: str
    starting_title: str
    thumbnail_text: str
    viewer_promise: str
    why_it_fits: str
    channel_fit: str
    confidence: float | None
    confidence_label: str
    selection_risk: str
    opening_hook: str
    ready: bool
    opportunity_score: float | None = None
    owner_evidence_status: str = "unavailable"
    owner_evidence_score: float | None = None
    owner_evidence_confidence: float | None = None
    owner_evidence_explanation: str = ""
    owner_supporting_videos: tuple[str, ...] = ()
    owner_history_video_count: int = 0
    owner_history_required_count: int = OWNER_PERFORMANCE_MIN_VIDEOS


@dataclass(frozen=True)
class NextVideoRunResult:
    channel_id: str
    analysis_mode: str
    scan_id: str
    evidence_map_id: str
    queue_version: int
    preview_version: int
    scan_reused: bool
    evidence_map_reused: bool
    signal_set_reused: bool
    queue_reused: bool
    preview_reused: bool
    recommendations: tuple[CreatorRecommendation, ...]

    opportunity_count: int = 0
    has_more: bool = False
    warnings: tuple[str, ...] = ()
    owner_sync_status: str = "not_connected"
    owner_sync_id: str = ""
    owner_sync_reused: bool = False
    owner_sync_video_count: int = 0
    owner_sync_country_count: int = 0
    owner_sync_warning: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class NextVideoOrchestrator:
    def __init__(
        self,
        channel: ChannelRef,
        settings: Settings,
        *,
        market_researcher: CreativeAgent,
        opportunity_strategist: CreativeAgent,
        channel_config: dict,
        public_api=None,
        owner_sync_service=auto_sync_owner_analytics,
        progress: ProgressCallback | None = None,
    ) -> None:
        self.channel = channel
        self.settings = settings
        self.market_researcher = market_researcher
        self.opportunity_strategist = opportunity_strategist
        self.channel_config = channel_config
        self.public_api = public_api
        self.owner_sync_service = owner_sync_service
        self.progress = progress or (lambda _stage, _message: None)

    def run(self, options: NextVideoOptions | None = None) -> NextVideoRunResult:
        options = options or NextVideoOptions()
        self._validate_options(options)
        generated_at = options.generated_at or _now()

        self._emit("strategy", "Studying your channel")
        loaded_profile = load_market_profile(self.channel)
        if loaded_profile is None:
            raise NextVideoSetupRequired("This channel needs a market profile first.")
        memory = load_channel_memory(self.channel)
        if memory is None:
            raise NextVideoSetupRequired("This channel needs a channel strategy first.")

        self._emit("owner", "Checking your channel performance")
        owner_sync = self._sync_owner_analytics(options)
        self._emit("owner", _owner_sync_message(owner_sync))

        public = self.settings.youtube.public
        access = resolve_market_analysis_access(public.approval_path)
        plan = build_market_research_plan(
            loaded_profile.profile,
            profile_source_path=loaded_profile.source_path,
            profile_source_sha256=loaded_profile.source_sha256,
            access=access,
            public_api_key_configured=bool(public.api_key),
            public_record_ttl_days=public.record_ttl_days,
            search_request_limit=public.search_request_limit,
            data_request_limit=public.data_request_limit,
            max_results_per_query=public.max_results_per_query,
            max_pages_per_query=public.max_pages_per_query,
        )

        self._emit("market", "Checking YouTube")
        api = self.public_api
        if api is None and not public.api_key:
            cached = (
                None
                if options.refresh
                else load_fresh_market_catalog(
                    self.channel,
                    profile_source_sha256=plan.profile_source_sha256,
                    as_of=generated_at,
                )
            )
            if cached is None or not _catalog_matches_plan(cached, plan):
                raise NextVideoSetupRequired(
                    "YouTube access is not configured. Add "
                    "OBIFY_YOUTUBE_PUBLIC_API_KEY to your environment or global Obify settings."
                )
        if api is None and public.api_key:
            api = build_public_youtube_api(
                public.api_key,
                num_retries=self.settings.youtube.max_retries,
            )
        if api is None:
            api = _UnavailablePublicApi()
        try:
            scan = scan_public_youtube_market(
                self.channel,
                plan=plan,
                tracked_channel_ids=loaded_profile.profile.tracked_channel_ids,
                own_channel_id=loaded_profile.profile.own_channel_id,
                api=api,
                options=MarketScanOptions(
                    captured_at=generated_at,
                    record_ttl_days=plan.public_record_ttl_days,
                    max_results_per_page=public.max_results_per_query,
                    max_pages_per_query=public.max_pages_per_query,
                    search_request_limit=public.search_request_limit,
                    data_request_limit=public.data_request_limit,
                    refresh=options.refresh,
                    query_progress=lambda current, total: self._emit(
                        "market", f"Checking YouTube query {current}/{total}"
                    ),
                    enrichment_progress=lambda kind, count: self._emit(
                        f"market-{kind}", _youtube_enrichment_message(kind, count)
                    ),
                ),
            )
        except PublicYouTubeApiError as exc:
            raise NextVideoSetupRequired(
                "YouTube access is not configured. Add OBIFY_YOUTUBE_PUBLIC_API_KEY "
                "to your environment or global Obify settings."
            ) from exc

        self._emit("market-summary", _youtube_scan_summary(scan))
        self._emit("analysis", "Finding useful patterns")
        evidence_map = load_market_evidence_map(self.channel)
        map_reused = bool(
            evidence_map is not None
            and evidence_map.scan_id == scan.catalog.scan_id
            and _timestamp(evidence_map.expires_at) > _timestamp(generated_at)
            and _creator_ready_evidence_map(evidence_map)
        )
        if not map_reused:
            evidence_map = build_market_evidence_map(
                scan.catalog,
                profile=loaded_profile.profile,
                research_plan=plan,
                agent=self.market_researcher,
                base_evidence_map=evidence_map,
                options=TopicClusteringOptions(
                    generated_at=generated_at,
                    max_records=options.max_records,
                    agent_timeout_sec=options.agent_timeout_sec,
                    batch_cache=MarketEvidenceBatchCache(self.channel, scan.catalog.scan_id),
                    agent_fallback="warn",
                    agent_batch_size=options.market_agent_batch_size,
                    agent_max_attempts=options.market_agent_max_attempts,
                    role_direction=agent_prompt_override(
                        self.channel_config, "market_researcher"
                    ),
                    batch_progress=lambda current, total: self._emit(
                        "analysis", f"Analyzing evidence batch {current}/{total}"
                    ),
                    batch_reuse_progress=lambda current, total: self._emit(
                        "analysis", f"Reusing analyzed evidence batch {current}/{total}"
                    ),
                ),
            )
            write_market_evidence_map(self.channel, evidence_map)
            if not _creator_ready_evidence_map(evidence_map):
                raise NextVideoError(_market_analysis_failure_message(evidence_map))
        assert evidence_map is not None

        signal_set = None
        signal_reused = False
        if access.mode == "approved_analytics":
            signal_set = load_market_signal_set(self.channel)
            signal_reused = bool(
                signal_set is not None
                and signal_set.scan_id == scan.catalog.scan_id
                and signal_set.evidence_map_id == evidence_map.evidence_map_id
                and _timestamp(signal_set.expires_at) > _timestamp(generated_at)
            )
            if not signal_reused:
                signal_set = build_market_signal_set(
                    scan.catalog,
                    evidence_map,
                    profile=loaded_profile.profile,
                    access=access,
                    generated_at=generated_at,
                )
                write_market_signal_set(self.channel, signal_set)
        self._emit("recommend", "Ranking the strongest opportunities")
        intelligence = self.channel_config.get("intelligence")
        intelligence = intelligence if isinstance(intelligence, dict) else {}
        recommendation = build_channel_recommendations(
            self.channel,
            memory,
            evidence_map=evidence_map,
            signal_set=signal_set,
            access=access,
            performance_snapshots=load_performance_snapshots(self.channel),
            owner_geography=load_latest_owner_geography(self.channel),
            generated_at=generated_at,
            options=RecommendationOptions(
                shortlist_size=options.pool_size,
                max_candidates=max(50, options.pool_size),
                duplicate_threshold=0.82,
                weights=configured_opportunity_weights(intelligence.get("opportunity_weights")),
            ),
        )

        self._emit("preview", "Preparing your choices")
        eligible = eligible_opportunity_preview_candidates(recommendation.queue)
        previews, preview_reused = _ensure_creator_previews(
            self.channel,
            recommendation.queue,
            evidence_map,
            memory=memory,
            agent=self.opportunity_strategist,
            options=options,
            generated_at=generated_at,
            role_direction=agent_prompt_override(
                self.channel_config, "opportunity_strategist"
            ),
        )
        target_count = min(options.limit, len(eligible))
        opportunity_by_id = {
            item.opportunity_id: item for item in recommendation.queue.opportunities
        }
        recommendations = tuple(
            _creator_recommendation(
                item,
                number=index,
                opportunity=opportunity_by_id.get(item.opportunity_id),
                owner_history_video_count=int(
                    recommendation.queue.metadata.get("owner_performance_video_count") or 0
                ),
            )
            for index, item in enumerate(previews.previews[:target_count], start=1)
        )
        if not recommendations:
            raise NextVideoError("Obify could not find an eligible next-video opportunity.")
        if any(not item.ready for item in recommendations):
            raise NextVideoError(
                "The creative previews need review. Retry after the configured agent is available."
            )

        scan_warnings = scan.manifest.warnings if scan.manifest is not None else plan.warnings
        warnings = tuple(
            dict.fromkeys(
                (
                    *scan_warnings,
                    *evidence_map.warnings,
                    *previews.warnings,
                    *((owner_sync.warning,) if owner_sync.warning else ()),
                )
            )
        )
        return NextVideoRunResult(
            channel_id=self.channel.channel_id,
            analysis_mode=recommendation.mode,
            scan_id=scan.catalog.scan_id,
            evidence_map_id=evidence_map.evidence_map_id,
            queue_version=recommendation.queue.document_version,
            preview_version=previews.document_version,
            scan_reused=scan.reused,
            evidence_map_reused=map_reused,
            signal_set_reused=signal_reused,
            queue_reused=recommendation.reused,
            preview_reused=preview_reused,
            recommendations=recommendations,
            opportunity_count=len(eligible),
            has_more=target_count < len(eligible),
            warnings=warnings,
            owner_sync_status=owner_sync.status,
            owner_sync_id=owner_sync.sync_id,
            owner_sync_reused=owner_sync.reused,
            owner_sync_video_count=owner_sync.video_count,
            owner_sync_country_count=owner_sync.country_count,
            owner_sync_warning=owner_sync.warning,
        )

    def _emit(self, stage: str, message: str) -> None:
        self.progress(stage, message)

    def _sync_owner_analytics(self, options: NextVideoOptions) -> OwnerAutoSyncResult:
        if self.owner_sync_service is None:
            return OwnerAutoSyncResult(status="not_connected")
        return self.owner_sync_service(
            self.channel,
            self.settings,
            refresh=options.refresh,
            progress=lambda message: self._emit("owner", message),
        )

    @staticmethod
    def _validate_options(options: NextVideoOptions) -> None:
        if not 1 <= options.limit <= 12:
            raise NextVideoError("next-video limit must be between 1 and 12")
        if not 1 <= options.pool_size <= 12:
            raise NextVideoError("next-video pool size must be between 1 and 12")
        if options.limit > options.pool_size:
            raise NextVideoError("next-video limit cannot exceed its opportunity pool")
        if options.agent_fallback != "block":
            raise NextVideoError("creator-ready next-video runs require agent fallback block")
        if not 1 <= options.market_agent_batch_size <= 25:
            raise NextVideoError("market agent batch size must be between 1 and 25")
        if not 1 <= options.market_agent_max_attempts <= 3:
            raise NextVideoError("market agent attempts must be between 1 and 3")
        if options.agent_timeout_sec <= 0:
            raise NextVideoError("agent timeout must be positive")


def _ensure_creator_previews(
    channel: ChannelRef,
    queue: NextVideoQueue,
    evidence_map: MarketEvidenceMap,
    *,
    memory: ChannelMemory,
    agent: CreativeAgent,
    options: NextVideoOptions,
    generated_at: str,
    role_direction: str | None = None,
):
    candidates = eligible_opportunity_preview_candidates(queue)
    target_ids = tuple(item.opportunity_id for item in candidates[: options.limit])
    if not target_ids:
        raise NextVideoError("Obify could not find an eligible next-video opportunity.")

    stored = load_opportunity_previews(channel)
    current = stored if _preview_set_matches(stored, queue, evidence_map) else None
    previews_by_id = (
        {item.opportunity_id: item for item in current.previews} if current is not None else {}
    )
    missing = [
        index
        for index, opportunity_id in enumerate(target_ids)
        if (
            opportunity_id not in previews_by_id or previews_by_id[opportunity_id].status != "ready"
        )
    ]
    if not missing and current is not None:
        return current, True

    generated_sets = []
    while missing:
        start = missing[0]
        end = start + 1
        while end in missing and end - start < 5:
            end += 1
        generated = build_opportunity_previews(
            queue,
            evidence_map,
            memory=memory,
            agent=agent,
            options=OpportunityPreviewOptions(
                limit=end - start,
                offset=start,
                generated_at=generated_at,
                agent_timeout_sec=options.agent_timeout_sec,
                agent_fallback=options.agent_fallback,
                role_direction=role_direction,
            ),
        )
        generated_sets.append(generated)
        previews_by_id.update((item.opportunity_id, item) for item in generated.previews)
        missing = [index for index in missing if not start <= index < end]

    template = generated_sets[-1]
    ordered = tuple(
        previews_by_id[item.opportunity_id]
        for item in candidates
        if item.opportunity_id in previews_by_id
    )
    warnings = tuple(
        dict.fromkeys(
            (
                *(current.warnings if current is not None else ()),
                *(warning for generated in generated_sets for warning in generated.warnings),
            )
        )
    )
    merged = replace(
        template,
        queue_document_version=queue.document_version,
        queue_input_fingerprint=str(queue.metadata.get("input_fingerprint") or ""),
        previews=ordered,
        warnings=warnings,
        agent_trace={
            **template.agent_trace,
            "preview_batches": len(generated_sets),
            "reused_preview_count": len(current.previews) if current is not None else 0,
        },
        selected_opportunity_id=None,
    )
    return (
        write_opportunity_previews(
            channel,
            merged,
            expected_version=stored.document_version if stored is not None else 0,
        ),
        False,
    )


def _preview_set_matches(previews, queue: NextVideoQueue, evidence_map: MarketEvidenceMap) -> bool:
    if previews is None or previews.evidence_map_id != evidence_map.evidence_map_id:
        return False
    if previews.analysis_version != OPPORTUNITY_PREVIEW_VERSION:
        return False
    fingerprint = str(queue.metadata.get("input_fingerprint") or "")
    if previews.queue_input_fingerprint and fingerprint:
        return previews.queue_input_fingerprint == fingerprint
    return previews.queue_document_version == queue.document_version


def _creator_recommendation(
    item: OpportunityPreview,
    *,
    number: int,
    opportunity=None,
    owner_history_video_count: int = 0,
) -> CreatorRecommendation:
    confidence = item.confidence
    owner_evidence = (
        opportunity.metadata.get("owner_performance", {})
        if opportunity is not None and isinstance(opportunity.metadata, dict)
        else {}
    )
    return CreatorRecommendation(
        number=number,
        opportunity_id=item.opportunity_id,
        topic=item.topic,
        starting_title=item.title_directions[0],
        thumbnail_text=item.thumbnail_concepts[0].overlay_text,
        viewer_promise=item.viewer_promise,
        why_it_fits=item.selection_case,
        channel_fit=item.channel_fit,
        confidence=confidence,
        confidence_label=_confidence_label(confidence, ready=item.status == "ready"),
        selection_risk=item.selection_risk,
        opening_hook=item.opening_hook,
        ready=item.status == "ready",
        opportunity_score=(getattr(opportunity, "overall_score", None) if opportunity is not None else None),
        owner_evidence_status=str(owner_evidence.get("status") or "unavailable"),
        owner_evidence_score=owner_evidence.get("fit_score"),
        owner_evidence_confidence=owner_evidence.get("evidence_confidence"),
        owner_evidence_explanation=str(owner_evidence.get("explanation") or ""),
        owner_supporting_videos=tuple(owner_evidence.get("supporting_video_titles") or ()),
        owner_history_video_count=owner_history_video_count,
    )


def _confidence_label(value: float | None, *, ready: bool) -> str:
    if value is None or not ready:
        return "Needs review"
    if value >= 0.75:
        return "High"
    if value >= 0.55:
        return "Medium"
    return "Low"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


class _UnavailablePublicApi:
    def __getattr__(self, _name):
        def unavailable(*_args, **_kwargs):
            raise PublicYouTubeApiError("public YouTube API key is not configured")

        return unavailable


def _creator_ready_evidence_map(evidence_map) -> bool:
    trace = evidence_map.agent_trace
    return (
        isinstance(trace, dict) and trace.get("status") == "accepted" and not trace.get("fallback")
    )


def _market_analysis_failure_message(evidence_map) -> str:
    trace = evidence_map.agent_trace if isinstance(evidence_map.agent_trace, dict) else {}
    raw_reasons = trace.get("fallback_reasons", ())
    if isinstance(raw_reasons, str):
        raw_reasons = (raw_reasons,)
    reasons = tuple(
        dict.fromkeys(str(reason).strip() for reason in raw_reasons if str(reason).strip())
    )
    if reasons:
        batch_count = len(raw_reasons)
        batch_note = f" ({batch_count} batches)" if batch_count > 1 else ""
        detail = "; ".join(reasons)
        return (
            f"Market analysis agent failed: {detail}{batch_note}. "
            "The collected YouTube evidence is saved; retry this command."
        )
    return (
        "Market analysis agent did not return creator-ready output. "
        "The collected YouTube evidence is saved; retry this command."
    )


def _catalog_matches_plan(catalog, plan) -> bool:
    return (
        catalog.analysis_mode == plan.analysis_mode
        and catalog.youtube_derived_metrics_approval_id == plan.youtube_derived_metrics_approval_id
        and catalog.youtube_api_project_id == plan.youtube_api_project_id
        and catalog.youtube_policy_version == plan.youtube_policy_version
        and catalog.approved_metric_families == plan.approved_metric_families
    )


def _youtube_enrichment_message(kind: str, count: int) -> str:
    if kind == "videos":
        noun = "video" if count == 1 else "videos"
        return f"Loading details for {count} {noun}"
    noun = "source channel" if count == 1 else "source channels"
    return f"Loading {count} {noun}"


def _youtube_scan_summary(scan) -> str:
    videos = _count_label(len(scan.catalog.videos), "video")
    channels = _count_label(len(scan.catalog.channels), "channel")
    if scan.reused:
        return f"Reused YouTube evidence: {videos}, {channels}"
    searches = _count_label(scan.quota.search_requests, "search", plural="searches")
    return f"YouTube scan complete: {searches}, {videos}, {channels}"


def _owner_sync_message(result: OwnerAutoSyncResult) -> str:
    if result.status == "reused":
        return f"Reused owner analytics: {result.video_count} videos"
    if result.status == "synced":
        return f"Owner analytics synchronized: {result.video_count} videos"
    if result.status == "unavailable":
        return (
            result.warning
            or "Owner analytics unavailable; continuing with saved and public evidence"
        )
    return "Owner analytics not connected; continuing with public evidence"

def _count_label(count: int, singular: str, *, plural: str | None = None) -> str:
    noun = singular if count == 1 else (plural or f"{singular}s")
    return f"{count} {noun}"
