import asyncio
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
