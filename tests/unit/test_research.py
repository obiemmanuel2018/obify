import asyncio
import os
from pathlib import Path

import pytest

from obify.research import (
    RawResearchResult,
    ResearchNormalizationError,
    ResearchRequest,
    ResearchService,
    load_research_dossier,
    normalize_research_result,
)
from obify.research.providers import ManualResearchProvider
from obify.research.briefs import build_research_brief, resolve_time_window
from obify.research.providers.gpt_researcher import (
    GPTResearcherProvider,
    check_gpt_researcher_readiness,
)
from obify.research.providers.tavily_topic_discovery import (
    TavilyTopicDiscoveryProvider,
    check_tavily_topic_discovery_readiness,
)
from obify.core.settings import ResearchSettings


def _request(tmp_path: Path) -> ResearchRequest:
    return ResearchRequest(
        query="What happened today?",
        content_path=tmp_path / "story.md",
        reporting_cutoff="2026-06-02T12:00:00+01:00",
    )


def _result() -> RawResearchResult:
    return RawResearchResult(
        report="A cited report.",
        sources=(
            {
                "id": "source_01",
                "url": "https://example.com/report",
                "title": "Official report",
                "source_type": "primary",
                "published_at": "2026-06-02T09:00:00+01:00",
            },
        ),
        claims=(
            {
                "id": "claim_01",
                "text": "The event occurred.",
                "source_ids": ["source_01"],
                "status": "supported",
                "confidence": "high",
            },
        ),
        quotes=(
            {
                "id": "quote_01",
                "text": "Confirmed.",
                "speaker": "Official source",
                "source_id": "source_01",
            },
        ),
        media_candidates=(
            {
                "id": "media_01",
                "kind": "image",
                "url": "https://example.com/image.jpg",
                "source_id": "source_01",
            },
        ),
        costs={"total_usd": 0.1},
    )


def test_normalize_research_result_builds_provider_neutral_dossier(tmp_path: Path):
    dossier = normalize_research_result(_request(tmp_path), _result())

    assert dossier.version == 1
    assert dossier.sources[0].id == "source_01"
    assert dossier.claims[0].source_ids == ("source_01",)
    assert dossier.media_candidates[0].usage == "review_required"
    assert dossier.metadata["normalized_at"]


def test_normalize_research_result_prunes_raw_only_sources_from_dossier(tmp_path: Path):
    result = RawResearchResult(
        report="The cited report links to https://example.com/referenced.",
        sources=(
            {
                "id": "source_01",
                "url": "https://example.com/referenced",
                "title": "Referenced report",
            },
            {
                "id": "source_02",
                "url": "https://example.com/scraped-but-unused",
                "title": "Scraped but unused",
            },
            {
                "id": "source_03",
                "url": "https://example.com/claim-source",
                "title": "Claim source",
            },
        ),
        claims=(
            {
                "id": "claim_01",
                "text": "The claim was verified.",
                "source_ids": ["source_03"],
            },
        ),
    )

    dossier = normalize_research_result(_request(tmp_path), result)

    assert [source.id for source in dossier.sources] == ["source_01", "source_03"]
    assert dossier.metadata["raw_source_count"] == 3
    assert dossier.metadata["dossier_source_count"] == 2


def test_normalize_research_result_derives_claims_for_report_only_dossier(tmp_path: Path):
    result = RawResearchResult(
        report="The report cites https://example.com/referenced.",
        sources=(
            {
                "id": "source_01",
                "url": "https://example.com/referenced",
                "title": "Referenced report",
            },
        ),
    )

    dossier = normalize_research_result(_request(tmp_path), result)

    assert dossier.claims[0].id == "claim_source_01"
    assert dossier.claims[0].source_ids == ("source_01",)
    assert dossier.claims[0].requires_attribution is True
    assert dossier.claims[0].metadata == {"derived_from": "report_source"}
    assert dossier.metadata["derived_claim_count"] == 1


def test_normalize_research_result_falls_back_to_context_when_report_is_empty(tmp_path: Path):
    result = RawResearchResult(
        report="",
        context="Retrieved note from https://example.com/referenced about the discovery angle.",
        sources=(
            {
                "id": "source_01",
                "url": "https://example.com/referenced",
                "title": "Referenced report",
            },
        ),
    )

    dossier = normalize_research_result(_request(tmp_path), result)

    assert dossier.report.startswith("GPT Researcher did not return a written report.")
    assert "Retrieved note" in dossier.report
    assert dossier.sources[0].id == "source_01"
    assert dossier.claims[0].metadata == {"derived_from": "report_source"}
    assert dossier.metadata["report_fallback"] is True


def test_normalize_research_result_rejects_empty_provider_result(tmp_path: Path):
    result = RawResearchResult(report="")

    with pytest.raises(ResearchNormalizationError, match="no report, context, or sources"):
        normalize_research_result(_request(tmp_path), result)


def test_normalize_research_result_rejects_unknown_claim_source(tmp_path: Path):
    result = RawResearchResult(
        report="A cited report.",
        sources=_result().sources,
        claims=(
            {
                "id": "claim_01",
                "text": "Unsupported reference.",
                "source_ids": ["source_missing"],
            },
        ),
    )

    with pytest.raises(ResearchNormalizationError, match="unknown ids"):
        normalize_research_result(_request(tmp_path), result)


def test_research_service_persists_raw_and_normalized_artifacts(tmp_path: Path):
    request = _request(tmp_path)
    cache_dir = tmp_path / "cache" / "research"
    service = ResearchService(ManualResearchProvider(_result()))

    dossier = asyncio.run(service.research(request, cache_dir=cache_dir))

    assert dossier.claims[0].id == "claim_01"
    assert (cache_dir / "request.json").exists()
    assert (cache_dir / "raw.json").exists()
    assert (cache_dir / "report.md").read_text(encoding="utf-8") == "A cited report."
    assert (cache_dir / "sources.json").exists()
    assert "source_01" in (cache_dir / "sources.json").read_text(encoding="utf-8")
    assert (cache_dir / "media-candidates.json").exists()
    assert (cache_dir / "costs.json").exists()
    assert load_research_dossier(cache_dir / "dossier.json") == dossier


def test_load_research_dossier_derives_claims_for_legacy_report_only_dossier(tmp_path: Path):
    path = tmp_path / "dossier.json"
    path.write_text(
        """{
  "version": 1,
  "request": {
    "query": "Legacy dossier",
    "content_path": "story.md"
  },
  "report": "A cited report.",
  "sources": [
    {
      "id": "source_01",
      "url": "https://example.com/report",
      "title": "Referenced report"
    }
  ],
  "claims": []
}
""",
        encoding="utf-8",
    )

    dossier = load_research_dossier(path)

    assert dossier.claims[0].id == "claim_source_01"
    assert dossier.claims[0].source_ids == ("source_01",)
    assert dossier.metadata["derived_claim_count"] == 1


def test_research_service_does_not_write_dossier_when_normalization_fails(tmp_path: Path):
    result = RawResearchResult(
        report="A report.",
        claims=(
            {
                "id": "claim_01",
                "text": "Unsupported reference.",
                "source_ids": ["source_missing"],
            },
        ),
    )
    cache_dir = tmp_path / "cache" / "research"
    service = ResearchService(ManualResearchProvider(result))

    with pytest.raises(ResearchNormalizationError):
        asyncio.run(service.research(_request(tmp_path), cache_dir=cache_dir))

    assert (cache_dir / "raw.json").exists()
    assert not (cache_dir / "dossier.json").exists()


def test_research_service_does_not_write_artifacts_when_provider_fails(tmp_path: Path):
    class FailingProvider:
        async def research(self, request):
            del request
            raise RuntimeError("provider unavailable")

    cache_dir = tmp_path / "cache" / "research"
    service = ResearchService(FailingProvider())

    with pytest.raises(RuntimeError, match="provider unavailable"):
        asyncio.run(service.research(_request(tmp_path), cache_dir=cache_dir))

    assert not cache_dir.exists()


def test_gpt_researcher_query_includes_story_source_material(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text(
        "---\n"
        "title: The Friday Ledger\n"
        "metadata:\n"
        "  desk: markets\n"
        "---\n\n"
        "# The Friday Ledger - Episode 01\n\n"
        "A company filed a late update after a sharp market move.",
        encoding="utf-8",
    )
    request = ResearchRequest(
        query="The Friday Ledger - Episode 01",
        content_path=story,
        reporting_cutoff="2026-06-03T06:32:04Z",
        content_mode="news",
        format_profile="reported_update",
    )

    query = build_research_brief(request, ResearchSettings(time_window="weekly")).query

    assert "Research objective: The Friday Ledger - Episode 01" in query
    assert (
        "Research time window: focus on developments from "
        "2026-06-01T00:00:00Z through 2026-06-03T06:32:04Z"
    ) in query
    assert "(the current weekly reporting window)" in query
    assert "Use older sources only for background" in query
    assert f"Local story file: {story}" not in query
    assert "Reporting cutoff:" not in query
    assert "Content mode:" not in query
    assert "Format:" not in query
    assert "Story brief/source material:" in query
    assert "A company filed a late update after a sharp market move." in query
    assert "title: The Friday Ledger" not in query


def test_gpt_researcher_query_uses_sectioned_research_context(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text(
        "---\ntitle: Sectioned Brief\n---\n\n"
        "# Episode Brief\n\nProducer context.\n\n"
        "# Research Direction\n\nUse recent evidence.\n\n"
        "## What To Investigate\n\n- current policy change\n\n"
        "## Source Priorities\n\n- official sources\n\n"
        "# Visual Direction\n\nDo not send this to research.",
        encoding="utf-8",
    )
    request = ResearchRequest(query="Sectioned Brief", content_path=story)

    query = build_research_brief(request).query

    assert "Use recent evidence." in query
    assert "current policy change" in query
    assert "official sources" in query
    assert "Producer context." in query
    assert "Do not send this to research." not in query


def test_gpt_researcher_discovery_query_ignores_story_context(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text(
        "# Episode Brief\n\n"
        "This episode belongs to The Friday Ledger.\n\n"
        "Describe the episode-specific idea, source material, or approved discovery result.\n\n"
        "# Research Direction\n\n"
        "- Track the strongest current US-China power economy update.\n"
        "- unsupported claims\n"
        "- generic filler\n",
        encoding="utf-8",
    )
    request = ResearchRequest(
        query="Episode 01",
        content_path=story,
        metadata={
            "channel": {"mode": "discovery_led", "beat": "US-China economy"},
        },
    )

    query = build_research_brief(request).query

    assert "Research objective: Discover the strongest current episode angle on this channel beat: US-China economy" in query
    assert "Story brief/source material:" not in query
    assert "strongest current US-China power economy update" not in query


def test_gpt_researcher_discovery_query_uses_channel_beat_as_objective(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text(
        "# Episode Brief\n\nDescribe the episode-specific idea.",
        encoding="utf-8",
    )
    request = ResearchRequest(
        query="Episode 01",
        content_path=story,
        metadata={
            "channel": {
                "mode": "discovery_led",
                "beat": "Weekly US-China power economy updates",
            },
        },
    )

    query = build_research_brief(request).query

    assert (
        "Research objective: Discover the strongest current episode angle on this channel beat: "
        "Weekly US-China power economy updates"
    ) in query
    assert "Research objective: Episode 01" not in query
    assert "Story brief/source material:" not in query


def test_gpt_researcher_discovery_query_allows_manual_query_override(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("# Episode Brief\n\nDescribe the episode-specific idea.", encoding="utf-8")
    request = ResearchRequest(
        query="Focus only on rare earth export controls this week",
        content_path=story,
        metadata={
            "query_override": True,
            "channel": {
                "mode": "discovery_led",
                "beat": "Weekly US-China power economy updates",
            },
        },
    )

    query = build_research_brief(request).query

    assert "Research objective: Focus only on rare earth export controls this week" in query
    assert "Discover the strongest current episode angle on this channel beat" not in query


def test_gpt_researcher_selected_topic_query_uses_story_context(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text(
        "# Story Details\n\n"
        "Use the selected discovery angle.\n\n"
        "# Discovery Result\n\n"
        "## Selected Topic 1: Rare earth talks\n\n"
        "Sources: https://www.reuters.com/world/china/rare-earth-talks\n\n"
        "# Existing Research\n\n"
        "A supplied analyst note says export licenses remain uncertain.",
        encoding="utf-8",
    )
    request = ResearchRequest(
        query="Rare earth talks",
        content_path=story,
        metadata={
            "discovery_stage": "selected_topic",
            "channel": {
                "mode": "discovery_led",
                "beat": "Weekly US-China power economy updates",
            },
        },
    )

    query = build_research_brief(request).query

    assert "Research objective: Rare earth talks" in query
    assert "Discover the strongest current episode angle on this channel beat" not in query
    assert "Story brief/source material:" in query
    assert "Selected Topic 1: Rare earth talks" in query
    assert "supplied analyst note" in query
    assert "Write a production research memo" in query
    assert "Write a discovery memo" not in query


def test_gpt_researcher_query_includes_channel_operating_brief(tmp_path: Path):
    story = tmp_path / "story.md"
    story.write_text("# Research Direction\n\nFind the strongest update.", encoding="utf-8")
    request = ResearchRequest(
        query="Latest update",
        content_path=story,
        metadata={
            "channel": {
                "mode": "discovery_led",
                "beat": "US-China economy",
                "audience": "policy viewers",
                "episode_goal": "explain the strongest current development",
            },
            "discovery": {
                "coverage_lanes": ["trade", "chips"],
                "selection_rules": ["freshness", "source strength"],
            },
            "research": {
                "source_priorities": ["official releases", "Reuters"],
                "avoid_sources": ["rumors"],
            },
        },
    )

    query = build_research_brief(request).query

    assert "Channel operating brief:" in query
    assert "Beat: US-China economy" in query
    assert "Coverage lanes: trade; chips" in query
    assert "Source priorities: official releases; Reuters" in query
    assert "identify multiple candidate episode stories" in query
    assert "recommend the strongest episode angle" in query
    assert "Expected report shape:" in query
    assert "Write a discovery memo for a news episode." in query


def test_tavily_topic_discovery_provider_builds_topic_shortlist(tmp_path: Path, monkeypatch):
    captured_payloads = []
    progress_events = []

    def fake_search(payload, api_key):
        captured_payloads.append(payload)
        assert api_key == "tavily-key"
        return {
            "results": [
                {
                    "title": "US and China reopen rare earth talks",
                    "url": "https://www.reuters.com/world/china/rare-earth-talks",
                    "content": "Negotiators returned to rare earth supply concerns this week.",
                    "score": 0.91,
                    "published_date": "2026-06-05",
                },
                {
                    "title": "Placeholder should be ignored",
                    "url": "https://example.com/fake",
                    "content": "Fake.",
                    "score": 0.99,
                },
            ],
            "images": [
                {
                    "url": "https://static.reuters.com/image.jpg",
                    "source_url": "https://www.reuters.com/world/china/rare-earth-talks",
                    "description": "Rare earth processing.",
                }
            ],
        }

    monkeypatch.setenv("TAVILY_API_KEY", "tavily-key")
    request = ResearchRequest(
        query="Episode 01",
        content_path=tmp_path / "story.md",
        reporting_cutoff="2026-06-06T14:05:00Z",
        metadata={
            "discovery_stage": "topics",
            "max_topics": 1,
            "channel": {"mode": "discovery_led", "beat": "Weekly US-China updates"},
            "discovery": {"coverage_lanes": ["rare earths"]},
        },
    )
    provider = TavilyTopicDiscoveryProvider(
        ResearchSettings(time_window="weekly"),
        search_client=fake_search,
        progress_callback=lambda event, data: progress_events.append((event, data)),
    )

    result = asyncio.run(provider.research(request))

    assert result.metadata["provider"] == "tavily"
    assert result.report.startswith("Topic shortlist for:")
    assert "## Topic 1: US and China reopen rare earth talks" in result.report
    assert "example.com" not in result.report
    assert result.sources[0]["url"] == "https://www.reuters.com/world/china/rare-earth-talks"
    assert result.media_candidates[0]["source_id"] == "source_01"
    assert captured_payloads[0]["topic"] == "news"
    assert captured_payloads[0]["start_date"] == "2026-06-01"
    assert captured_payloads[0]["end_date"] == "2026-06-06"
    events = [event for event, _data in progress_events]
    assert events[0] == "planning"
    assert events[-2:] == ["ranking", "complete"]
    assert events.count("search_start") == 2
    assert events.count("search_done") == 2


def test_tavily_topic_discovery_caps_lane_queries_by_default(tmp_path: Path, monkeypatch):
    captured_payloads = []

    def fake_search(payload, api_key):
        del api_key
        captured_payloads.append(payload)
        return {
            "results": [
                {
                    "title": f"Result {len(captured_payloads)}",
                    "url": f"https://www.reuters.com/world/result-{len(captured_payloads)}",
                    "content": "Current update.",
                    "score": 0.5,
                }
            ]
        }

    monkeypatch.setenv("TAVILY_API_KEY", "tavily-key")
    request = ResearchRequest(
        query="Episode 01",
        content_path=tmp_path / "story.md",
        metadata={
            "discovery_stage": "topics",
            "channel": {"mode": "discovery_led", "beat": "Weekly US-China updates"},
            "discovery": {
                "coverage_lanes": [
                    "tariffs",
                    "chips",
                    "rare earths",
                    "macro",
                    "companies",
                    "geopolitics",
                ]
            },
        },
    )
    provider = TavilyTopicDiscoveryProvider(
        ResearchSettings(),
        search_client=fake_search,
    )

    asyncio.run(provider.research(request))

    assert len(captured_payloads) == 3


def test_tavily_topic_discovery_limits_query_length(tmp_path: Path, monkeypatch):
    captured_payloads = []

    def fake_search(payload, api_key):
        del api_key
        captured_payloads.append(payload)
        return {
            "results": [
                {
                    "title": f"Result {len(captured_payloads)}",
                    "url": f"https://www.reuters.com/world/result-{len(captured_payloads)}",
                    "content": "Current update.",
                    "score": 0.5,
                }
            ]
        }

    monkeypatch.setenv("TAVILY_API_KEY", "tavily-key")
    request = ResearchRequest(
        query="Episode 01",
        content_path=tmp_path / "story.md",
        metadata={
            "discovery_stage": "topics",
            "channel": {
                "mode": "discovery_led",
                "beat": (
                    "Fast, source-backed explainers on the news where AI, big tech, money, "
                    "markets, crypto, regulation, jobs, and global power collide. Prioritize "
                    "stories with clear consequences for ordinary people, founders, creators, "
                    "workers, investors, and African/global-south audiences watching the future "
                    "arrive in real time."
                ),
            },
            "discovery": {
                "coverage_lanes": [
                    "AI product launches, model releases, pricing changes, and platform shifts",
                    "visual potential for charts, timelines, maps, product screenshots, or comparisons",
                ]
            },
        },
    )
    provider = TavilyTopicDiscoveryProvider(
        ResearchSettings(),
        search_client=fake_search,
    )

    asyncio.run(provider.research(request))

    assert captured_payloads
    assert all(len(payload["query"]) <= 400 for payload in captured_payloads)
    assert captured_payloads[0]["query"].endswith("latest news")
    assert captured_payloads[1]["query"].endswith("latest development")


def test_gpt_researcher_resolves_calendar_time_windows(tmp_path: Path):
    request = ResearchRequest(
        query="Calendar windows",
        content_path=tmp_path / "story.md",
        reporting_cutoff="2026-06-03T06:32:04Z",
    )

    daily = resolve_time_window(request, ResearchSettings(time_window="daily"))
    weekly = resolve_time_window(request, ResearchSettings(time_window="weekly"))
    monthly = resolve_time_window(request, ResearchSettings(time_window="monthly"))

    assert daily
    assert weekly
    assert monthly
    assert daily[0].isoformat().replace("+00:00", "Z") == "2026-06-03T00:00:00Z"
    assert weekly[0].isoformat().replace("+00:00", "Z") == "2026-06-01T00:00:00Z"
    assert monthly[0].isoformat().replace("+00:00", "Z") == "2026-06-01T00:00:00Z"
    assert daily[1] == weekly[1] == monthly[1]


def test_gpt_researcher_query_falls_back_when_story_file_is_missing(tmp_path: Path):
    request = ResearchRequest(
        query="Missing story",
        content_path=tmp_path / "story.md",
    )

    query = build_research_brief(request).query

    assert "Research objective: Missing story" in query
    assert "Story brief/source material:" not in query


def test_gpt_researcher_provider_maps_sources_images_context_and_costs(tmp_path: Path, monkeypatch):
    captured_env = {}
    captured_kwargs = {}
    monkeypatch.setenv("FAST_LLM", "caller-fast")

    class FakeResearcher:
        def __init__(self, **kwargs):
            captured_kwargs.update(kwargs)
            self.kwargs = kwargs

        async def conduct_research(self):
            captured_env.update(
                {
                    "FAST_LLM": os.environ.get("FAST_LLM"),
                    "SMART_LLM": os.environ.get("SMART_LLM"),
                    "STRATEGIC_LLM": os.environ.get("STRATEGIC_LLM"),
                    "EMBEDDING": os.environ.get("EMBEDDING"),
                    "RETRIEVER": os.environ.get("RETRIEVER"),
                    "DEEP_RESEARCH_BREADTH": os.environ.get("DEEP_RESEARCH_BREADTH"),
                    "DEEP_RESEARCH_DEPTH": os.environ.get("DEEP_RESEARCH_DEPTH"),
                    "DEEP_RESEARCH_CONCURRENCY": os.environ.get("DEEP_RESEARCH_CONCURRENCY"),
                    "TOTAL_WORDS": os.environ.get("TOTAL_WORDS"),
                    "MAX_ITERATIONS": os.environ.get("MAX_ITERATIONS"),
                    "MAX_SEARCH_RESULTS_PER_QUERY": os.environ.get(
                        "MAX_SEARCH_RESULTS_PER_QUERY"
                    ),
                    "CURATE_SOURCES": os.environ.get("CURATE_SOURCES"),
                    "SCRAPER": os.environ.get("SCRAPER"),
                }
            )
            return ["context one", "context two"]

        async def write_report(self):
            return "Fixture report."

        def get_research_sources(self):
            return [
                {
                    "url": "https://example.com/source",
                    "title": "Source title",
                    "publisher": "Example Publisher",
                    "content": "Relevant excerpt.",
                    "source_type": "primary",
                }
            ]

        def get_research_images(self):
            return [
                {
                    "url": "https://example.com/image.jpg",
                    "caption": "Source image",
                    "source_url": "https://example.com/source",
                }
            ]

        def get_research_context(self):
            return "Collected context."

        def get_costs(self):
            return 0.25

    provider = GPTResearcherProvider(
        ResearchSettings(
            depth="standard",
            report_type="research_report",
            fast_llm="openai:gpt-4o-mini",
            smart_llm="openai:gpt-4o",
            strategic_llm="openai:gpt-4.1",
            embedding="openai:text-embedding-3-small",
            curate_sources=True,
            scraper="tavily_extract",
        ),
        researcher_cls=FakeResearcher,
    )

    result = asyncio.run(provider.research(_request(tmp_path)))

    assert result.report == "Fixture report."
    assert result.context == "Collected context."
    assert result.sources[0]["url"] == "https://example.com/source"
    assert result.sources[0]["content_excerpt"] == "Relevant excerpt."
    assert result.media_candidates[0]["usage"] == "review_required"
    assert result.media_candidates[0]["source_id"] == "source_01"
    assert result.costs == {"estimated_total_usd": 0.25}
    assert result.metadata["provider"] == "gpt_researcher"
    assert result.metadata["report_type"] == "deep"
    assert result.metadata["smart_llm"] == "openai:gpt-4o"
    assert result.metadata["deep_research_breadth"] == 2
    assert result.metadata["deep_research_depth"] == 1
    assert result.metadata["timeout_sec"] == 900.0
    assert result.metadata["time_window"] is None
    assert result.metadata["time_window_start"] is None
    assert result.metadata["time_window_end"] is None
    assert captured_kwargs["report_source"] == "web"
    assert captured_kwargs["report_type"] == "deep"
    assert getattr(captured_kwargs["tone"], "name", captured_kwargs["tone"]) in {
        "Objective",
        "objective",
    }
    assert captured_env == {
        "FAST_LLM": "openai:gpt-4o-mini",
        "SMART_LLM": "openai:gpt-4o",
        "STRATEGIC_LLM": "openai:gpt-4.1",
        "EMBEDDING": "openai:text-embedding-3-small",
        "RETRIEVER": "tavily",
        "DEEP_RESEARCH_BREADTH": "2",
        "DEEP_RESEARCH_DEPTH": "1",
        "DEEP_RESEARCH_CONCURRENCY": "2",
        "TOTAL_WORDS": "1800",
        "MAX_ITERATIONS": "2",
        "MAX_SEARCH_RESULTS_PER_QUERY": "5",
        "CURATE_SOURCES": "true",
        "SCRAPER": "tavily_extract",
    }
    assert os.environ.get("FAST_LLM") == "caller-fast"


def test_gpt_researcher_provider_quick_depth_uses_shallow_research(tmp_path: Path):
    calls = []
    captured_env = {}
    captured_kwargs = {}

    class FakeResearcher:
        def __init__(self, **kwargs):
            captured_kwargs.update(kwargs)

        async def conduct_research(self):
            captured_env.update(
                {
                    "MAX_ITERATIONS": os.environ.get("MAX_ITERATIONS"),
                    "MAX_SEARCH_RESULTS_PER_QUERY": os.environ.get(
                        "MAX_SEARCH_RESULTS_PER_QUERY"
                    ),
                    "TOTAL_WORDS": os.environ.get("TOTAL_WORDS"),
                    "DEEP_RESEARCH_BREADTH": os.environ.get("DEEP_RESEARCH_BREADTH"),
                }
            )
            calls.append(("conduct_research", None))
            return [{"url": "https://example.com/source", "title": "Quick"}]

        async def write_report(self):
            calls.append(("write_report", None))
            return "Quick report."

        def get_research_sources(self):
            return [{"url": "https://example.com/source", "title": "Quick"}]

        def get_costs(self):
            return {"estimated_total_usd": 0.01}

    provider = GPTResearcherProvider(
        ResearchSettings(depth="quick"),
        researcher_cls=FakeResearcher,
    )

    result = asyncio.run(provider.research(_request(tmp_path)))

    assert result.report == "Quick report."
    assert captured_kwargs["report_type"] == "research_report"
    assert captured_kwargs["query"].endswith(
        "Do not cite generic publisher homepages."
    )
    assert calls[0][0] == "conduct_research"
    assert calls[1][0] == "write_report"
    assert captured_env == {
        "MAX_ITERATIONS": "1",
        "MAX_SEARCH_RESULTS_PER_QUERY": "3",
        "TOTAL_WORDS": "900",
        "DEEP_RESEARCH_BREADTH": None,
    }


def test_gpt_researcher_provider_uses_source_document_and_domain_controls(tmp_path: Path):
    captured = {}

    class FakeResearcher:
        def __init__(self, **kwargs):
            captured.update(kwargs)

        async def conduct_research(self):
            return "Seeded context."

        async def write_report(self):
            return "Seeded report."

    request = ResearchRequest(
        query="Seeded story",
        content_path=tmp_path / "story.md",
        metadata={
            "research": {
                "source_urls": ["https://example.com/source"],
                "document_urls": ["https://example.com/doc.pdf"],
                "query_domains": ["commerce.gov", "ustr.gov"],
                "agent": "Investigative news researcher",
                "role": "Prioritize primary public records.",
                "headers": {"retrievers": "tavily,duckduckgo"},
            }
        },
    )
    provider = GPTResearcherProvider(
        ResearchSettings(depth="standard", complement_source_urls=False),
        researcher_cls=FakeResearcher,
    )

    result = asyncio.run(provider.research(request))

    assert result.report == "Seeded report."
    assert captured["report_source"] == "hybrid"
    assert captured["source_urls"] == ["https://example.com/source"]
    assert captured["document_urls"] == ["https://example.com/doc.pdf"]
    assert captured["query_domains"] == ["commerce.gov", "ustr.gov"]
    assert captured["complement_source_urls"] is False
    assert captured["agent"] == "Investigative news researcher"
    assert captured["role"] == "Prioritize primary public records."
    assert captured["headers"] == {"retrievers": "tavily,duckduckgo"}


def test_gpt_researcher_provider_recovers_sources_from_report_links(tmp_path: Path):
    class FakeResearcher:
        def __init__(self, **kwargs):
            del kwargs

        async def conduct_research(self):
            return ""

        async def write_report(self):
            return (
                "The update cites [Commerce release](https://www.commerce.gov/news/export-controls) "
                "and background from https://www.csis.org/analysis/us-china-technology-rivalry."
            )

        def get_research_sources(self):
            return []

    provider = GPTResearcherProvider(
        ResearchSettings(depth="standard"),
        researcher_cls=FakeResearcher,
    )

    result = asyncio.run(provider.research(_request(tmp_path)))

    assert [source["url"] for source in result.sources] == [
        "https://www.commerce.gov/news/export-controls",
        "https://www.csis.org/analysis/us-china-technology-rivalry",
    ]
    assert result.sources[0]["title"] == "Commerce release"
    assert result.sources[0]["metadata"] == {"recovered_from": "report_text"}


def test_gpt_researcher_provider_recovers_sources_from_common_attributes(tmp_path: Path):
    class FakeResearcher:
        def __init__(self, **kwargs):
            del kwargs
            self.visited_urls = ["https://ustr.gov/source"]

        async def conduct_research(self):
            return ""

        async def write_report(self):
            return "Report text."

        def get_research_sources(self):
            return []

    provider = GPTResearcherProvider(
        ResearchSettings(depth="standard"),
        researcher_cls=FakeResearcher,
    )

    result = asyncio.run(provider.research(_request(tmp_path)))

    assert result.sources[0]["url"] == "https://ustr.gov/source"


def test_gpt_researcher_provider_deep_depth_uses_recursive_mode(tmp_path: Path):
    captured = {}

    class FakeResearcher:
        def __init__(self, **kwargs):
            captured["kwargs"] = kwargs

        async def conduct_research(self):
            captured["env"] = {
                "DEEP_RESEARCH_BREADTH": os.environ.get("DEEP_RESEARCH_BREADTH"),
                "DEEP_RESEARCH_DEPTH": os.environ.get("DEEP_RESEARCH_DEPTH"),
                "DEEP_RESEARCH_CONCURRENCY": os.environ.get("DEEP_RESEARCH_CONCURRENCY"),
                "TOTAL_WORDS": os.environ.get("TOTAL_WORDS"),
            }
            return "Deep context."

        async def write_report(self):
            return "Deep report."

    provider = GPTResearcherProvider(
        ResearchSettings(depth="deep"),
        researcher_cls=FakeResearcher,
    )

    result = asyncio.run(provider.research(_request(tmp_path)))

    assert result.report == "Deep report."
    assert captured["kwargs"]["report_type"] == "deep"
    assert captured["env"] == {
        "DEEP_RESEARCH_BREADTH": "4",
        "DEEP_RESEARCH_DEPTH": "2",
        "DEEP_RESEARCH_CONCURRENCY": "4",
        "TOTAL_WORDS": "2500",
    }
    assert result.metadata["report_type"] == "deep"
    assert result.metadata["deep_research_breadth"] == 4
    assert result.metadata["deep_research_depth"] == 2
    assert result.metadata["timeout_sec"] == 1800.0


def test_gpt_researcher_provider_reports_research_timeout(tmp_path: Path):
    class SlowResearcher:
        def __init__(self, **kwargs):
            del kwargs

        async def conduct_research(self):
            await asyncio.sleep(0.01)
            return "Late context."

    provider = GPTResearcherProvider(
        ResearchSettings(depth="deep", timeout_sec=0.001),
        researcher_cls=SlowResearcher,
    )

    with pytest.raises(TimeoutError, match="deep research timed out after"):
        asyncio.run(provider.research(_request(tmp_path)))


def test_gpt_researcher_readiness_reports_missing_package_and_keys(monkeypatch):
    import importlib.metadata

    def missing_package(name):
        del name
        raise importlib.metadata.PackageNotFoundError

    monkeypatch.setattr("importlib.metadata.version", missing_package)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)

    issues = check_gpt_researcher_readiness(ResearchSettings())
    messages = [issue.message for issue in issues]

    assert any("gpt-researcher package is required" in message for message in messages)
    assert "OPENAI_API_KEY is required for GPT Researcher OpenAI access" in messages
    assert "TAVILY_API_KEY is required for GPT Researcher Tavily access" in messages


def test_gpt_researcher_readiness_reports_broken_package_dependency(monkeypatch):
    monkeypatch.setattr("importlib.metadata.version", lambda name: "0.12.3")
    monkeypatch.setattr(
        "obify.research.providers.gpt_researcher._load_gpt_researcher",
        lambda: (_ for _ in ()).throw(
            RuntimeError(
                "gpt-researcher could not import one of its dependencies (langchain.docstore)"
            )
        ),
    )
    monkeypatch.setenv("OPENAI_API_KEY", "openai")
    monkeypatch.setenv("TAVILY_API_KEY", "tavily")

    issues = check_gpt_researcher_readiness(ResearchSettings())

    assert len(issues) == 1
    assert "langchain.docstore" in issues[0].message


def test_gpt_researcher_readiness_requires_anthropic_key_when_anthropic_llm_selected(monkeypatch):
    monkeypatch.setattr("importlib.metadata.version", lambda name: "1.0.0")
    monkeypatch.setattr("obify.research.providers.gpt_researcher._load_gpt_researcher", lambda: object)
    monkeypatch.setenv("OPENAI_API_KEY", "openai")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("TAVILY_API_KEY", "tavily")

    issues = check_gpt_researcher_readiness(
        ResearchSettings(
            fast_llm="Anthropic/claude-haiku-4-5",
            smart_llm="Anthropic/claude-sonnet-4-5",
            strategic_llm="Anthropic/claude-sonnet-4-5",
            embedding="openai:text-embedding-3-small",
        )
    )
    messages = [issue.message for issue in issues]

    assert messages == ["ANTHROPIC_API_KEY is required for GPT Researcher Anthropic access"]


def test_tavily_topic_discovery_readiness_requires_tavily_key(monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)

    issues = check_tavily_topic_discovery_readiness(ResearchSettings())

    assert len(issues) == 1
    assert issues[0].message == "TAVILY_API_KEY is required for Tavily topic discovery"
