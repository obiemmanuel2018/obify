import json
from pathlib import Path

import pytest

from obify.editorial import EditorialVerificationError, verify_scene_writer_artifact
from obify.planning.development.models import ContentDevelopmentRequest
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult
from obify.planning.development.pipeline.artifacts import write_stage_artifact
from obify.planning.development.pipeline.runner import (
    DEVELOPMENT_CACHE_VERSION,
    DevelopmentPipelineError,
    _with_editorial_verification,
    run_development_stage,
)


def test_news_verification_accepts_supported_scene_claims():
    report = verify_scene_writer_artifact(
        _news_request(),
        _scene_writer_data(),
    )

    assert report.ok is True
    assert report.policy == "cited_claims"
    assert report.checked_scene_ids == ("scene_01",)
    assert report.checked_claim_ids == ("claim_01",)


def test_news_verification_rejects_reported_scene_without_claims():
    data = _scene_writer_data()
    data["scenes"][0]["claim_ids"] = []

    with pytest.raises(EditorialVerificationError, match="no claim_ids"):
        verify_scene_writer_artifact(_news_request(), data)


def test_news_verification_rejects_unknown_scene_source():
    data = _scene_writer_data()
    data["scenes"][0]["source_ids"] = ["source_missing"]

    with pytest.raises(EditorialVerificationError, match="unknown source_id"):
        verify_scene_writer_artifact(_news_request(), data)


def test_news_verification_requires_qualified_language_for_disputed_claims():
    request = _news_request(claim_status="disputed")

    with pytest.raises(EditorialVerificationError, match="without qualified language"):
        verify_scene_writer_artifact(request, _scene_writer_data())

    qualified = _scene_writer_data()
    qualified["scenes"][0]["voiceover"] = "According to the report, the update was confirmed."
    assert verify_scene_writer_artifact(request, qualified).ok is True


def test_news_verification_requires_quote_attribution():
    request = _news_request(
        quotes=[
            {
                "id": "quote_01",
                "text": "The update was confirmed.",
                "source_id": "source_01",
            }
        ]
    )
    data = _scene_writer_data()
    data["scenes"][0]["voiceover"] = 'The statement said, "The update was confirmed."'
    data["scenes"][0]["quote_ids"] = ["quote_01"]

    with pytest.raises(EditorialVerificationError, match="speaker attribution"):
        verify_scene_writer_artifact(request, data)


def test_documentary_verification_remains_non_blocking_without_dossier():
    request = ContentDevelopmentRequest(
        path=Path("story.md"),
        frontmatter={},
        title="Documentary",
        body="A narrative source.",
    )

    report = verify_scene_writer_artifact(
        request,
        {"scenes": [{"id": "scene_01", "voiceover": "A narrative line."}]},
    )

    assert report.ok is True
    assert report.policy == "source_sensitive"
    assert report.metadata["strict"] is False


def test_pipeline_verification_persists_passed_report_and_adds_locked_artifact(tmp_path: Path):
    request = _news_request(path=tmp_path / "story.md")
    context = DevelopmentChainContext(
        request=request,
        artifacts=(StageResult("scene_writer", "written", _scene_writer_data()),),
    )

    verified = _with_editorial_verification(context)

    artifact = verified.artifacts[-1]
    assert artifact.stage == "editorial_verification"
    assert artifact.data["ok"] is True
    report_path = tmp_path / "cache" / "editorial" / "verification.json"
    assert json.loads(report_path.read_text(encoding="utf-8"))["ok"] is True


def test_pipeline_verification_persists_failed_report_before_stopping(tmp_path: Path):
    request = _news_request(path=tmp_path / "story.md")
    context = DevelopmentChainContext(
        request=request,
        artifacts=(
            StageResult(
                "scene_writer",
                "written",
                {"scenes": [{"id": "scene_01", "voiceover": "A reported line."}]},
            ),
        ),
    )

    with pytest.raises(DevelopmentPipelineError, match="editorial verification failed"):
        _with_editorial_verification(context)

    report_path = tmp_path / "cache" / "editorial" / "verification.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["ok"] is False
    assert {item["code"] for item in report["issues"]} >= {
        "missing_scene_claims",
        "missing_scene_sources",
    }


def test_selective_presentation_stage_stops_before_provider_when_cached_news_scene_fails(tmp_path: Path):
    request = _news_request(path=tmp_path / "story.md")
    cache_dir = tmp_path / "cache" / "development"
    _cached(cache_dir, "01-producer.json", "producer", {})
    _cached(cache_dir, "02-story-editor.json", "story_editor", {})
    _cached(
        cache_dir,
        "03-scene-writer.json",
        "scene_writer",
        {"scenes": [{"id": "scene_01", "voiceover": "A reported line."}]},
    )

    class Provider:
        invoked = False

        def invoke_stage(self, agent_input, context):
            del agent_input, context
            self.invoked = True
            raise AssertionError("provider should not be invoked")

    provider = Provider()

    with pytest.raises(DevelopmentPipelineError, match="editorial verification failed"):
        run_development_stage(
            request,
            "presentation_director",
            stage_provider=provider,
        )

    assert provider.invoked is False


def _news_request(
    *,
    path: Path = Path("story.md"),
    claim_status: str = "supported",
    quotes: list[dict] | None = None,
) -> ContentDevelopmentRequest:
    return ContentDevelopmentRequest(
        path=path,
        frontmatter={},
        title="News Update",
        body="Reported source material.",
        content_mode="news",
        format_profile="reported_update",
        reporting_cutoff="2026-06-02T12:00:00+01:00",
        research_dossier={
            "version": 1,
            "report": "A cited report.",
            "sources": [
                {
                    "id": "source_01",
                    "url": "https://example.com/report",
                    "title": "Official report",
                }
            ],
            "claims": [
                {
                    "id": "claim_01",
                    "text": "The update was confirmed.",
                    "source_ids": ["source_01"],
                    "status": claim_status,
                }
            ],
            "quotes": quotes or [],
            "media_candidates": [],
            "open_questions": [],
            "conflicts": [],
        },
    )


def _scene_writer_data() -> dict:
    return {
        "scenes": [
            {
                "id": "scene_01",
                "title": "Confirmed Update",
                "voiceover": "The update was confirmed.",
                "claim_ids": ["claim_01"],
                "source_ids": ["source_01"],
                "quote_ids": [],
            }
        ]
    }


def _cached(cache_dir: Path, filename: str, stage: str, data: dict) -> None:
    write_stage_artifact(
        cache_dir,
        filename,
        StageResult(
            stage=stage,
            summary="cached",
            data={**data, "cache_version": DEVELOPMENT_CACHE_VERSION},
        ),
    )
