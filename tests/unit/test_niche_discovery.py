from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from types import SimpleNamespace

import yaml
from click.testing import CliRunner

from obify.agents import AgentInput, AgentResult
from obify.agents.structured_outputs import NicheStrategistAgentOutput, output_model_for_role
from obify.app.cli.main import cli
from obify.app.niche_channel import (
    NicheDiscoveryOrchestrator,
    NicheRunOptions,
)
from obify.app.settings import Settings
from obify.domain.market_catalog import MarketEvidenceCatalog
from obify.domain.market_intelligence import (
    MarketAnalysisAccess,
    PublicChannelRecord,
    PublicEvidenceLifecycle,
    PublicVideoRecord,
)
from obify.domain.niche_discovery import NicheDiscoveryBrief
from obify.intelligence.market.collection.query_plan import build_market_research_plan
from obify.intelligence.niche import (
    NicheDiscoveryOptions,
    build_niche_market_profile,
    generate_niche_angles,
    load_niche_discovery_report,
    review_niche_evidence,
    write_niche_discovery_report,
)


@dataclass
class SequenceNicheAgent:
    responses: list[dict[str, Any]]
    name: str = "fixture_niche_strategist"
    role: str = "niche_strategist"
    calls: list[AgentInput] = field(default_factory=list)

    def run(self, inputs: AgentInput) -> AgentResult:
        self.calls.append(inputs)
        payload = self.responses.pop(0)
        return AgentResult(
            intent=payload,
            confidence=0.8,
            metadata={"provider": "fixture", "model": "fixture-model"},
        )


def test_niche_discovery_generates_reviews_and_round_trips_source_linked_report(
    tmp_path: Path,
) -> None:
    candidates = _candidate_payload()
    reviewed = _review_payload(candidates)
    agent = SequenceNicheAgent([candidates, reviewed])
    brief = NicheDiscoveryBrief(
        interest="personal finance",
        audience="young workers rebuilding after expensive money mistakes",
        regions=("US",),
    )

    draft = generate_niche_angles(
        brief,
        agent=agent,
        options=NicheDiscoveryOptions(
            candidate_count=3,
            queries_per_angle=1,
            generated_at="2026-07-18T12:00:00Z",
        ),
    )
    profile = build_niche_market_profile(draft)
    plan = build_market_research_plan(
        profile,
        profile_source_path=f"niche-discovery/{draft.run_id}",
        profile_source_sha256="profile-hash",
        access=MarketAnalysisAccess(mode="catalog", reason="test catalog"),
        public_api_key_configured=True,
        public_record_ttl_days=30,
        search_request_limit=100,
        data_request_limit=1_000,
        max_results_per_query=10,
    )
    catalog = _catalog(draft.run_id, plan)

    report = review_niche_evidence(
        draft,
        catalog=catalog,
        research_plan=plan,
        agent=agent,
    )
    path = write_niche_discovery_report(tmp_path, report)
    loaded = load_niche_discovery_report(tmp_path, report.run_id)

    assert report.status == "recommended"
    assert report.recommended_angle_id == "money-recovery"
    assert report.creator_selection_required is True
    assert report.analysis_mode == "catalog"
    assert "no custom demand" in report.recommendation_basis
    assert len(report.angle("money-recovery").evidence_record_ids) == 2
    assert path.exists()
    assert loaded == report
    assert len(agent.calls) == 2
    assert agent.calls[1].context["approved_market_metrics"] is None


def test_niche_review_refuses_winner_without_independent_sources() -> None:
    candidates = _candidate_payload()
    reviewed = _review_payload(candidates)
    reviewed["angles"][0]["evidence_record_ids"] = ["youtube-video-video-1"]
    agent = SequenceNicheAgent([candidates, reviewed])
    draft = generate_niche_angles(
        NicheDiscoveryBrief(interest="money", audience="working adults"),
        agent=agent,
        options=NicheDiscoveryOptions(candidate_count=3, queries_per_angle=1),
    )
    profile = build_niche_market_profile(draft)
    plan = build_market_research_plan(
        profile,
        profile_source_path="test",
        profile_source_sha256="test",
        access=MarketAnalysisAccess(mode="catalog", reason="test"),
        public_api_key_configured=True,
        public_record_ttl_days=30,
        search_request_limit=100,
        data_request_limit=1_000,
        max_results_per_query=10,
    )

    report = review_niche_evidence(
        draft,
        catalog=_catalog(draft.run_id, plan),
        research_plan=plan,
        agent=agent,
    )

    assert report.status == "insufficient_evidence"
    assert report.recommended_angle_id is None


def test_creator_can_create_standard_channel_from_selected_niche(tmp_path: Path) -> None:
    candidates = _candidate_payload()
    agent = SequenceNicheAgent([candidates])
    draft = generate_niche_angles(
        NicheDiscoveryBrief(interest="money", audience="working adults"),
        agent=agent,
        options=NicheDiscoveryOptions(candidate_count=3, queries_per_angle=1),
    )
    write_niche_discovery_report(tmp_path, draft)

    result = CliRunner().invoke(
        cli,
        [
            "--content-root",
            str(tmp_path),
            "niche",
            "create-channel",
            "money-recovery-lab",
            "--angle",
            "money-recovery",
        ],
    )

    assert result.exit_code == 0, result.output
    channel = tmp_path / "channels" / "money-recovery-lab"
    config = yaml.safe_load((channel / "channel.yaml").read_text(encoding="utf-8"))
    strategy = yaml.safe_load(
        (channel / "strategy" / "channel-strategy.yaml").read_text(encoding="utf-8")
    )
    profile = yaml.safe_load(
        (channel / "strategy" / "market-profile.yaml").read_text(encoding="utf-8")
    )
    origin = json.loads(
        (channel / "cache" / "intelligence" / "niche-origin.json").read_text(encoding="utf-8")
    )
    assert config["audience"] == "workers recovering from costly money mistakes"
    assert config["agents"]["roles"]["niche_strategist"] is True
    assert strategy["channel_promise"].startswith("Help workers recover")
    assert profile["niche"] == "financial recovery after common money mistakes"
    assert profile["seed_queries"] == ["recover from expensive money mistakes"]
    assert origin["creator_selected"] is True


def test_creator_niche_orchestrator_runs_shared_evidence_workflow(
    tmp_path: Path,
    monkeypatch,
) -> None:
    candidates = _candidate_payload()
    agent = SequenceNicheAgent([candidates, _review_payload(candidates)])
    progress: list[tuple[str, str]] = []

    def fake_scan(channel, *, plan, options, **_kwargs):
        options.query_progress(1, len(plan.queries))
        options.enrichment_progress("videos", 6)
        options.enrichment_progress("channels", 3)
        return SimpleNamespace(
            catalog=_catalog(channel.channel_id, plan),
            manifest=SimpleNamespace(warnings=()),
            reused=False,
            quota=SimpleNamespace(search_requests=3),
        )

    from obify.app import niche_channel

    monkeypatch.setattr(niche_channel, "scan_public_youtube_market", fake_scan)
    result = NicheDiscoveryOrchestrator(
        Settings(content_root=tmp_path),
        agent=agent,
        public_api=object(),
        progress=lambda stage, message: progress.append((stage, message)),
    ).run(
        NicheDiscoveryBrief(interest="money", audience="working adults"),
        NicheRunOptions(
            candidate_count=3,
            queries_per_angle=1,
            generated_at="2026-07-18T12:00:00Z",
        ),
    )

    assert result.report.status == "recommended"
    assert result.report.recommended_angle_id == "money-recovery"
    assert result.report_path.exists()
    assert [stage for stage, _message in progress] == [
        "ideas",
        "youtube",
        "youtube",
        "youtube-videos",
        "youtube-channels",
        "youtube-summary",
        "review",
        "choices",
    ]
    assert progress[2][1].startswith("Checking YouTube query 1/")
    assert progress[3][1] == "Loading details for 6 videos"
    assert progress[4][1] == "Loading 3 source channels"
    assert progress[5][1] == "YouTube scan complete: 3 searches, 6 videos, 6 channels"


def test_niche_strategist_is_a_native_planning_role() -> None:
    assert output_model_for_role("niche_strategist") is NicheStrategistAgentOutput


def _candidate_payload() -> dict[str, Any]:
    return {
        "stage": "candidate_generation",
        "angles": [
            _angle(
                "money-recovery",
                "Money Recovery Lab",
                "financial recovery after common money mistakes",
                "workers recovering from costly money mistakes",
                "Help workers recover from expensive mistakes with practical, shame-free plans.",
                "recover from expensive money mistakes",
            ),
            _angle(
                "hidden-costs",
                "The Hidden Cost Desk",
                "hidden costs in ordinary financial decisions",
                "working adults who feel their money disappears",
                "Expose the overlooked costs inside ordinary money decisions.",
                "hidden costs ordinary financial decisions",
            ),
            _angle(
                "money-systems",
                "Money Systems Studio",
                "simple financial systems for inconsistent earners",
                "freelancers and variable-income workers",
                "Build resilient money systems for income that changes every month.",
                "money systems variable income workers",
            ),
        ],
    }


def _review_payload(candidates: dict[str, Any]) -> dict[str, Any]:
    evidence = {
        "money-recovery": ["youtube-video-video-1", "youtube-video-video-2"],
        "hidden-costs": ["youtube-video-video-3", "youtube-video-video-4"],
        "money-systems": ["youtube-video-video-5", "youtube-video-video-6"],
    }
    angles = [
        {
            "angle_id": angle["angle_id"],
            "evidence_record_ids": evidence[angle["angle_id"]],
            "evidence_summary": "The supplied records show repeatable editorial territory.",
            "risks": angle["risks"],
            "unknowns": ["Public catalog evidence cannot predict channel performance."],
        }
        for angle in candidates["angles"]
    ]
    return {
        "stage": "evidence_review",
        "angles": angles,
        "recommended_angle_id": "money-recovery",
        "alternative_angle_ids": ["hidden-costs", "money-systems"],
        "recommendation_rationale": (
            "This is the clearest audience-promise fit and has source-linked editorial runway."
        ),
        "unknowns": ["No private retention, CTR, or revenue data is available."],
    }


def _angle(
    angle_id: str,
    name: str,
    niche: str,
    audience: str,
    promise: str,
    query: str,
) -> dict[str, Any]:
    return {
        "angle_id": angle_id,
        "name": name,
        "niche": niche,
        "target_audience": audience,
        "channel_promise": promise,
        "differentiation": "A precise viewer situation and a repeatable practical lens.",
        "seed_queries": [query],
        "content_pillars": ["diagnosis", "recovery plans", "prevention"],
        "first_video_ideas": [
            f"A practical starting point for {name}",
            f"The first decision to fix in {name}",
            f"A seven-day reset for {name}",
            f"What most advice misses about {name}",
            f"A realistic case study for {name}",
        ],
        "suggested_channel_names": [name],
        "production_fit": "Strong fit for Obify's sourced documentary explainer workflow.",
        "risks": ["The promise must remain specific."],
        "unknowns": [],
    }


def _catalog(run_id: str, plan) -> MarketEvidenceCatalog:
    lifecycle = PublicEvidenceLifecycle(
        retrieved_at="2026-07-18T12:00:00Z",
        refresh_by="2026-08-17T12:00:00Z",
        delete_by="2026-08-17T12:00:00Z",
    )
    videos = tuple(
        PublicVideoRecord(
            record_id=f"youtube-video-video-{index}",
            video_id=f"video-{index}",
            channel_id=f"channel-{index}",
            title=f"Public source title {index}",
            description="A current public discussion of this viewer problem.",
            published_at="2026-07-10T00:00:00Z",
            duration="PT8M",
            category_id="27",
            statistics={"viewCount": index * 100},
            source_url=f"https://www.youtube.com/watch?v=video-{index}",
            lifecycle=lifecycle,
        )
        for index in range(1, 7)
    )
    channels = tuple(
        PublicChannelRecord(
            record_id=f"youtube-channel-channel-{index}",
            channel_id=f"channel-{index}",
            title=f"Source Channel {index}",
            description="",
            published_at=None,
            country="US",
            statistics={"subscriberCount": index * 1000},
            source_url=f"https://www.youtube.com/channel/channel-{index}",
            lifecycle=lifecycle,
        )
        for index in range(1, 7)
    )
    query_video_ids = {
        query.query_id: (f"video-{index * 2 - 1}", f"video-{index * 2}")
        for index, query in enumerate(plan.queries, start=1)
    }
    return MarketEvidenceCatalog(
        scan_id="market-scan-nichefixture",
        channel_id=run_id,
        profile_source_sha256="profile-hash",
        analysis_mode="catalog",
        generated_at="2026-07-18T12:00:00Z",
        expires_at="2026-08-17T12:00:00Z",
        manifest_path="cache/intelligence/public-youtube/manifest.json",
        catalog_path="cache/intelligence/public-youtube/catalog.json",
        videos=videos,
        channels=channels,
        query_video_ids=query_video_ids,
        tracked_channel_video_ids={},
    )
