from __future__ import annotations

from pathlib import Path

from obify.domain import EpisodePlan
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.plan.foundation.production_brief_defaults import default_brief
from obify.pipeline.stages.plan.foundation.production_brief_metadata import (
    creative_brief_metadata,
)
from obify.pipeline.stages.plan.foundation.production_brief_research import (
    research_dossier_from_settings,
)
from obify.pipeline.stages.plan.foundation.production_brief_stage import ProductionBriefStage


def _context(tmp_path: Path, **settings: object) -> PipelineContext:
    root = tmp_path / "episode-001"
    root.mkdir()
    return PipelineContext(
        project_root=root,
        episode_id="episode-001",
        settings={"title": "Draft episode", "prompt": "Explain a source-grounded topic.", **settings},
    )


def test_default_brief_preserves_deterministic_fallback_and_research_inference(
    tmp_path: Path,
) -> None:
    context = _context(tmp_path, prompt="A historical investigation into a disputed claim.")

    brief = default_brief(context)

    assert brief.title == "Draft episode"
    assert brief.research_need == "standard"
    assert brief.metadata["source"] == "deterministic"
    assert brief.metadata["creative_brief"]["viewer_promise"]


def test_research_dossier_parser_preserves_sources_claims_and_metadata() -> None:
    dossier = research_dossier_from_settings(
        {
            "topic": "Fee chain",
            "summary": "A source summary.",
            "sources": [{"id": "source-1", "title": "Primary record", "url": "https://example.test"}],
            "claims": [{"id": "claim-1", "claim": "A supported claim", "sources": ["source-1"]}],
            "metadata": {"status": "supplied"},
        }
    )

    assert dossier is not None
    assert dossier.sources[0].source_id == "source-1"
    assert dossier.claims[0].source_ids == ("source-1",)
    assert dossier.metadata["status"] == "supplied"
    assert dossier.metadata["source"] == "settings"


def test_creative_metadata_uses_fallbacks_for_missing_agent_fields() -> None:
    metadata = creative_brief_metadata(
        {"premise": "Money disappears through small fees."},
        fallback_title="Small fees",
        fallback_premise="Money disappears through small fees.",
    )

    assert metadata["title_angle"] == "Small fees"
    assert metadata["viewer_promise"] == "Money disappears through small fees"
    assert "money object" in metadata["visual_click_object"]


def test_stage_compatibility_import_and_state_update(tmp_path: Path) -> None:
    context = _context(tmp_path, research_need="never")
    state = PipelineState(episode=EpisodePlan(episode_id="episode-001", title="Draft episode"))

    updated = ProductionBriefStage().run(context, state)

    assert updated.production_brief is not None
    assert updated.production_brief.research_need == "none"
    assert updated.research is None
