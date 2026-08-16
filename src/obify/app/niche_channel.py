"""Application services for evidence-backed niche discovery and channel creation."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import yaml

from obify.agents import CreativeAgent
from obify.agents.runtime import DEFAULT_AGENT_TIMEOUT_SEC
from obify.app.settings import Settings
from obify.domain.niche_discovery import (
    NicheAngle,
    NicheDiscoveryBrief,
    NicheDiscoveryReport,
)
from obify.intelligence.market.collection.query_plan import (
    MarketResearchPlan,
    build_market_research_plan,
)
from obify.intelligence.market.collection.scan import MarketScanOptions, scan_public_youtube_market
from obify.intelligence.market.operations.service import cleanup_expired_market_data
from obify.intelligence.market.operations.compliance import resolve_market_analysis_access
from obify.intelligence.niche import (
    NicheDiscoveryOptions,
    build_niche_market_profile,
    generate_niche_angles,
    load_niche_discovery_report,
    niche_discovery_run_root,
    review_niche_evidence,
    write_niche_discovery_report,
)
from obify.intelligence.youtube import build_public_youtube_api
from obify.storage import ChannelRef


ProgressCallback = Callable[[str, str], None]
_CHANNEL_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


class NicheChannelError(ValueError):
    """Raised when a creator-facing niche run or scaffold handoff is unsafe."""


@dataclass(frozen=True)
class NicheRunOptions:
    candidate_count: int = 3
    queries_per_angle: int = 2
    max_results: int = 10
    generated_at: str = ""
    dry_run: bool = False
    agent_timeout_sec: float = DEFAULT_AGENT_TIMEOUT_SEC
    refresh: bool = False


@dataclass(frozen=True)
class NicheRunResult:
    report: NicheDiscoveryReport
    research_plan: MarketResearchPlan
    report_path: Path
    scan_reused: bool
    report_reused: bool = False


@dataclass(frozen=True)
class NicheChannelCreation:
    channel_id: str
    channel_name: str
    channel_path: Path
    angle: NicheAngle


class NicheDiscoveryOrchestrator:
    """Compose niche agents, public YouTube evidence, and durable reports."""

    def __init__(
        self,
        settings: Settings,
        *,
        agent: CreativeAgent,
        public_api=None,
        progress: ProgressCallback | None = None,
    ) -> None:
        self.settings = settings
        self.agent = agent
        self.public_api = public_api
        self.progress = progress or (lambda _stage, _message: None)

    def run(
        self,
        brief: NicheDiscoveryBrief,
        options: NicheRunOptions | None = None,
    ) -> NicheRunResult:
        options = options or NicheRunOptions()
        self._cleanup_expired_runs()
        public = self.settings.youtube.public
        access = resolve_market_analysis_access(public.approval_path)
        cached = (
            None if options.refresh else load_niche_discovery_report(self.settings.content_root)
        )
        if (
            cached is not None
            and cached.brief == brief
            and cached.status != "draft"
            and len(cached.angles) >= options.candidate_count
            and not _report_is_expired(cached)
        ):
            profile = build_niche_market_profile(cached)
            profile_material = json.dumps(asdict(profile), sort_keys=True, separators=(",", ":"))
            plan = build_market_research_plan(
                profile,
                profile_source_path=f"niche-discovery/{cached.run_id}",
                profile_source_sha256=hashlib.sha256(profile_material.encode("utf-8")).hexdigest(),
                access=access,
                public_api_key_configured=bool(public.api_key),
                public_record_ttl_days=public.record_ttl_days,
                search_request_limit=public.search_request_limit,
                data_request_limit=public.data_request_limit,
                max_results_per_query=options.max_results,
                max_pages_per_query=1,
            )
            self.progress("choices", "Reusing saved channel directions")
            return NicheRunResult(
                report=cached,
                research_plan=plan,
                report_path=(
                    niche_discovery_run_root(self.settings.content_root, cached.run_id)
                    / "report.json"
                ),
                scan_reused=True,
                report_reused=True,
            )

        self.progress("ideas", "Developing distinct channel directions")
        draft = generate_niche_angles(
            brief,
            agent=self.agent,
            options=NicheDiscoveryOptions(
                candidate_count=options.candidate_count,
                queries_per_angle=options.queries_per_angle,
                generated_at=options.generated_at,
                agent_timeout_sec=options.agent_timeout_sec,
            ),
        )
        report_path = write_niche_discovery_report(self.settings.content_root, draft)
        profile = build_niche_market_profile(draft)
        profile_material = json.dumps(asdict(profile), sort_keys=True, separators=(",", ":"))
        plan = build_market_research_plan(
            profile,
            profile_source_path=f"niche-discovery/{draft.run_id}",
            profile_source_sha256=hashlib.sha256(profile_material.encode("utf-8")).hexdigest(),
            access=access,
            public_api_key_configured=bool(public.api_key),
            public_record_ttl_days=public.record_ttl_days,
            search_request_limit=public.search_request_limit,
            data_request_limit=public.data_request_limit,
            max_results_per_query=options.max_results,
            max_pages_per_query=1,
        )
        if options.dry_run:
            return NicheRunResult(
                report=draft,
                research_plan=plan,
                report_path=report_path,
                scan_reused=False,
            )

        api = self.public_api
        if api is None:
            if not public.api_key:
                raise NicheChannelError(
                    "YouTube access is not configured. Add "
                    "OBIFY_YOUTUBE_PUBLIC_API_KEY to your environment or global Obify settings."
                )
            api = build_public_youtube_api(
                public.api_key,
                num_retries=self.settings.youtube.max_retries,
            )

        self.progress("youtube", "Checking public YouTube evidence")
        run_root = niche_discovery_run_root(self.settings.content_root, draft.run_id)
        run_root.mkdir(parents=True, exist_ok=True)
        run_channel = ChannelRef(root=run_root, channel_id=draft.run_id)
        scan = scan_public_youtube_market(
            run_channel,
            plan=plan,
            tracked_channel_ids=(),
            api=api,
            options=MarketScanOptions(
                captured_at=options.generated_at,
                record_ttl_days=plan.public_record_ttl_days,
                max_results_per_page=options.max_results,
                max_pages_per_query=1,
                refresh=options.refresh,
                search_request_limit=public.search_request_limit,
                data_request_limit=public.data_request_limit,
                query_progress=lambda current, total: self.progress(
                    "youtube", f"Checking YouTube query {current}/{total}"
                ),
                enrichment_progress=lambda kind, count: self.progress(
                    f"youtube-{kind}", _youtube_enrichment_message(kind, count)
                ),
            ),
        )

        self.progress("youtube-summary", _youtube_scan_summary(scan))
        self.progress("review", "Comparing the strongest channel directions")
        report = review_niche_evidence(
            draft,
            catalog=scan.catalog,
            research_plan=plan,
            agent=self.agent,
            warnings=scan.manifest.warnings if scan.manifest else (),
            agent_timeout_sec=options.agent_timeout_sec,
        )
        report_path = write_niche_discovery_report(self.settings.content_root, report)
        self.progress("choices", "Preparing your channel choices")
        return NicheRunResult(
            report=report,
            research_plan=plan,
            report_path=report_path,
            scan_reused=scan.reused,
        )

    def _cleanup_expired_runs(self) -> None:
        runs_root = self.settings.content_root / "niche-discovery" / "runs"
        if not runs_root.exists():
            return
        for path in runs_root.iterdir():
            if path.is_dir() and path.name.startswith("niche-run-"):
                cleanup_expired_market_data(
                    ChannelRef(root=path, channel_id=path.name),
                    apply=True,
                )


def create_channel_from_niche(
    content_root: Path,
    report: NicheDiscoveryReport,
    *,
    angle_id: str,
    channel_id: str,
    channel_name: str | None = None,
    force: bool = False,
    visual_preset: str | None = None,
    visual_strength: str | None = None,
) -> NicheChannelCreation:
    """Create a normal channel scaffold from an explicit creator selection."""

    if _report_is_expired(report):
        raise NicheChannelError(
            "This niche report has expired. Run obify new-channel again before creating it."
        )
    angle = report.angle(angle_id)
    if angle is None:
        raise NicheChannelError(f"Unknown niche angle: {angle_id}")
    slug = _channel_slug(channel_id)
    channel_root = content_root / "channels" / slug
    if channel_root.exists() and not force:
        raise NicheChannelError(
            f"Channel already exists: {channel_root}. Choose another channel folder."
        )
    name = (channel_name or angle.suggested_channel_names[0]).strip()
    if not name:
        raise NicheChannelError("Channel name cannot be empty.")

    from obify.app.cli.commands import (
        _channel_config,
        _create_channel_workspace,
        _write_channel_yaml_if_missing,
    )

    _create_channel_workspace(
        channel_root,
        channel_id=slug,
        name=name,
        force=force,
        visual_preset=visual_preset,
        visual_strength=visual_strength,
    )
    config = _channel_config(
        channel_id=slug,
        name=name,
        visual_preset=visual_preset,
        visual_strength=visual_strength,
    )
    config["audience"] = angle.target_audience
    config["agents"]["roles"]["niche_strategist"] = True
    _write_channel_yaml_if_missing(channel_root / "channel.yaml", config, force=True)
    _write_yaml(
        channel_root / "strategy" / "channel-strategy.yaml",
        _strategy(slug, angle, formats=report.brief.formats),
    )
    _write_yaml(
        channel_root / "strategy" / "market-profile.yaml",
        _market_profile(slug, report, angle),
    )
    _write_json(
        channel_root / "cache" / "intelligence" / "niche-origin.json",
        {
            "schema_version": 1,
            "run_id": report.run_id,
            "angle_id": angle.angle_id,
            "report_status": report.status,
            "creator_selected": True,
            "source_report": str(
                niche_discovery_run_root(content_root, report.run_id) / "report.json"
            ),
        },
    )
    return NicheChannelCreation(
        channel_id=slug,
        channel_name=name,
        channel_path=channel_root,
        angle=angle,
    )


def _report_is_expired(report: NicheDiscoveryReport) -> bool:
    if report.expires_at is None:
        return False
    candidate = report.expires_at.strip().replace("Z", "+00:00")
    expires = datetime.fromisoformat(candidate)
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    return expires.astimezone(timezone.utc) <= datetime.now(timezone.utc)


def _channel_slug(value: str) -> str:
    slug = value.strip()
    if not _CHANNEL_ID_RE.fullmatch(slug):
        raise NicheChannelError(
            "Channel folder can contain letters, numbers, dots, underscores, and hyphens."
        )
    return slug


def _strategy(channel_id: str, angle: NicheAngle, *, formats: tuple[str, ...]) -> dict:
    return {
        "schema_version": 1,
        "document_version": 1,
        "channel_id": channel_id,
        "channel_promise": angle.channel_promise,
        "target_audience": angle.target_audience,
        "content_pillars": list(angle.content_pillars),
        "exclusions": [],
        "preferred_formats": list(formats),
        "duration_bands_sec": [],
        "voice_principles": [],
        "evidence_principles": ["Separate sourced facts from inference and creative judgment."],
        "visual_principles": [],
        "packaging_principles": [],
        "retention_principles": [],
        "goals": ["Build a consistent library around the selected channel promise."],
        "priorities": list(angle.content_pillars),
        "selected_opportunity_id": None,
        "opportunities": [],
    }


def _market_profile(
    channel_id: str,
    report: NicheDiscoveryReport,
    angle: NicheAngle,
) -> dict:
    return {
        "schema_version": 1,
        "channel_id": channel_id,
        "niche": angle.niche,
        "audience": angle.target_audience,
        "language": report.brief.language,
        "regions": list(report.brief.regions),
        "formats": list(report.brief.formats),
        "horizon_days": report.brief.horizon_days,
        "seed_topics": list(angle.content_pillars),
        "seed_queries": list(angle.seed_queries),
        "exclusions": list(report.brief.constraints),
        "own_channel_id": None,
        "tracked_channel_ids": [],
        "objectives": ["Find current source-rich opportunities within the selected angle."],
        "max_queries": 20,
    }


def _write_yaml(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(value, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )


def _write_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n",
        encoding="utf-8",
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


def _count_label(count: int, singular: str, *, plural: str | None = None) -> str:
    noun = singular if count == 1 else (plural or f"{singular}s")
    return f"{count} {noun}"
