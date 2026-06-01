from pathlib import Path

import pytest

from obify.core.settings import PlanningSettings, PresentationPlanningSettings
from obify.planning.development.agents import build_stage_agent_input
from obify.planning.development.agents.base import RoleAgentError
from obify.planning.development.agents.presentation_director.run import (
    normalize_artifact,
    run,
)
from obify.planning.development.pipeline.context import (
    DevelopmentChainContext,
    StageResult,
)
from obify.planning.development.pipeline.runner import ROLE_AGENT_SPECS
from obify.planning.development.models import StoryDevelopmentRequest


def _context() -> DevelopmentChainContext:
    request = StoryDevelopmentRequest(
        path=Path("story.md"),
        frontmatter={},
        title="A Documentary",
        body="Source story.",
    )
    return DevelopmentChainContext(request=request).add(
        StageResult(
            stage="scene_writer",
            summary="Scenes written.",
            data={
                "scenes": [
                    {"id": "scene-01"},
                    {"id": "scene-02"},
                ]
            },
        )
    )


def _artifact(**overrides) -> StageResult:
    data = {
        "version": 1,
        "treatment": {
            "template_family": "documentary",
            "style_pack": "documentary_editorial",
            "mood": "archival",
        },
        "scenes": [
            {
                "scene_id": "scene-01",
                "pattern": "archive_focus",
                "intensity": "medium",
                "purpose": "Frame the evidence.",
            },
            {
                "scene_id": "scene-02",
                "pattern": "timeline_beat",
                "intensity": "high",
                "purpose": "Clarify chronology.",
                "props": {"date": "1987"},
            },
        ],
    }
    data.update(overrides)
    return StageResult(
        stage="presentation_director",
        summary="Presentation selected.",
        data=data,
    )


def test_presentation_director_fallback_returns_valid_semantic_intent():
    artifact = run(_context(), PlanningSettings())

    assert artifact.stage == "presentation_director"
    assert artifact.data["treatment"]["template_family"] == "documentary"
    assert [scene["scene_id"] for scene in artifact.data["scenes"]] == [
        "scene-01",
        "scene-02",
    ]


def test_presentation_director_fallback_uses_configured_presentation_family():
    artifact = run(
        _context(),
        PlanningSettings(
            presentation=PresentationPlanningSettings(
                template_family="news",
                style_pack="news_editorial",
            )
        ),
    )

    assert artifact.data["treatment"]["template_family"] == "news"
    assert artifact.data["treatment"]["style_pack"] == "news_editorial"


def test_presentation_director_normalizes_episode_treatment_alias():
    artifact = _artifact(
        treatment=None,
        episode_treatment={
            "template_family": "documentary",
            "style_pack": "documentary_editorial",
        },
    )
    del artifact.data["treatment"]

    normalized = normalize_artifact(artifact, _context())

    assert "episode_treatment" not in normalized.data
    assert normalized.data["treatment"]["style_pack"] == "documentary_editorial"


def test_presentation_director_validates_against_artifact_template_family():
    artifact = _artifact(
        treatment={
            "template_family": "news",
            "style_pack": "news_editorial",
        },
        scenes=[
            {
                "scene_id": "scene-01",
                "pattern": "chapter_card",
                "intensity": "medium",
                "props": {"title": "The Opening"},
            },
            {
                "scene_id": "scene-02",
                "pattern": "source_lower_third",
                "intensity": "low",
                "props": {"source": "Archive interview"},
            },
        ],
    )

    normalized = normalize_artifact(artifact, _context())

    assert normalized.data["treatment"]["template_family"] == "news"


def test_presentation_director_rejects_unregistered_pattern():
    artifact = _artifact()
    artifact.data["scenes"][0]["pattern"] = "custom_react_component"

    with pytest.raises(RoleAgentError, match="outside template family"):
        normalize_artifact(artifact, _context())


def test_presentation_director_rejects_renderer_specific_fields():
    artifact = _artifact()
    artifact.data["scenes"][0]["css"] = "position: absolute"

    with pytest.raises(RoleAgentError, match="unsupported fields: css"):
        normalize_artifact(artifact, _context())


def test_presentation_director_accepts_registered_semantic_props():
    artifact = _artifact()
    artifact.data["scenes"][0] = {
        "scene_id": "scene-01",
        "pattern": "kinetic_quote",
        "intensity": "medium",
        "props": {
            "quote": "The records disappeared before anyone asked why.",
            "attribution": "Archive interview, 1987",
        },
    }

    normalized = normalize_artifact(artifact, _context())

    assert normalized.data["scenes"][0]["props"]["quote"].startswith("The records")


def test_presentation_director_rejects_missing_required_semantic_props():
    artifact = _artifact()
    artifact.data["scenes"][0] = {
        "scene_id": "scene-01",
        "pattern": "kinetic_quote",
        "intensity": "medium",
    }

    with pytest.raises(RoleAgentError, match="missing required props: quote"):
        normalize_artifact(artifact, _context())


def test_presentation_director_rejects_unregistered_semantic_props():
    artifact = _artifact()
    artifact.data["scenes"][0]["props"] = {"animation_duration": "40"}

    with pytest.raises(RoleAgentError, match="unsupported props: animation_duration"):
        normalize_artifact(artifact, _context())


def test_presentation_director_requires_every_scene_assignment():
    artifact = _artifact()
    artifact.data["scenes"].pop()

    with pytest.raises(RoleAgentError, match="missing scene assignments: scene-02"):
        normalize_artifact(artifact, _context())


def test_presentation_director_constraints_are_exposed_to_agent():
    payload = build_stage_agent_input(
        "presentation_director",
        _context(),
        PlanningSettings(),
    )

    assert payload["stage"] == "presentation_director"
    assert "presentation" in payload["input"]
    assert "documentary_editorial" in payload["input"]
    assert "timeline_beat" in payload["input"]
    assert '"kinetic_quote"' in payload["input"]
    assert '"required": true' in payload["input"]


def test_presentation_director_constraints_use_configured_catalog():
    payload = build_stage_agent_input(
        "presentation_director",
        _context(),
        PlanningSettings(
            presentation=PresentationPlanningSettings(
                template_family="news",
                style_pack="news_editorial",
            )
        ),
    )

    assert '"selected_template_family": "news"' in payload["input"]
    assert "news_editorial" in payload["input"]


def test_pipeline_orders_presentation_director_before_visual_director():
    stages = [(filename, role) for filename, role, _, _ in ROLE_AGENT_SPECS]

    assert stages == [
        ("01-producer.json", "producer"),
        ("02-story-editor.json", "story_editor"),
        ("03-scene-writer.json", "scene_writer"),
        ("04-presentation-director.json", "presentation_director"),
        ("05-visual-director.json", "visual_director"),
        ("06-sound-music-designer.json", "sound_music_designer"),
    ]
