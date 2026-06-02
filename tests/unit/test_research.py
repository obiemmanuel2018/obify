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
from obify.research.providers.gpt_researcher import (
    GPTResearcherProvider,
    check_gpt_researcher_readiness,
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
    assert (cache_dir / "media-candidates.json").exists()
    assert (cache_dir / "costs.json").exists()
    assert load_research_dossier(cache_dir / "dossier.json") == dossier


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


def test_gpt_researcher_provider_maps_sources_images_context_and_costs(tmp_path: Path, monkeypatch):
    captured_env = {}
    monkeypatch.setenv("FAST_LLM", "caller-fast")

    class FakeResearcher:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        async def conduct_research(self):
            captured_env.update(
                {
                    "FAST_LLM": os.environ.get("FAST_LLM"),
                    "SMART_LLM": os.environ.get("SMART_LLM"),
                    "STRATEGIC_LLM": os.environ.get("STRATEGIC_LLM"),
                    "EMBEDDING": os.environ.get("EMBEDDING"),
                    "RETRIEVER": os.environ.get("RETRIEVER"),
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
    assert result.metadata["smart_llm"] == "openai:gpt-4o"
    assert captured_env == {
        "FAST_LLM": "openai:gpt-4o-mini",
        "SMART_LLM": "openai:gpt-4o",
        "STRATEGIC_LLM": "openai:gpt-4.1",
        "EMBEDDING": "openai:text-embedding-3-small",
        "RETRIEVER": "tavily",
    }
    assert os.environ.get("FAST_LLM") == "caller-fast"


def test_gpt_researcher_provider_quick_depth_uses_quick_search(tmp_path: Path):
    calls = []

    class FakeResearcher:
        def __init__(self, **kwargs):
            del kwargs

        async def quick_search(self, *, query):
            calls.append(("quick_search", query))
            return [{"url": "https://example.com/source", "title": "Quick"}]

        async def write_report(self, **kwargs):
            calls.append(("write_report", kwargs))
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
    assert calls[0][0] == "quick_search"
    assert calls[1] == ("write_report", {"ext_context": [{"url": "https://example.com/source", "title": "Quick"}]})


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


def test_gpt_researcher_readiness_requires_anthropic_key_when_anthropic_llm_selected(monkeypatch):
    monkeypatch.setattr("importlib.metadata.version", lambda name: "1.0.0")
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
