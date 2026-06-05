import json
from pathlib import Path

import pytest

from obify.core.settings import (
    DevelopmentSettings,
    PlanningSettings,
    PresentationPlanningSettings,
)
from obify.planning.development.agents import build_stage_agent_input
from obify.planning.development.agents.base import RoleAgentError
from obify.planning.development.agents.presentation_director.run import (
    normalize_artifact,
    run,
)
from obify.planning.development.agents.presentation_director.constraints import (
    presentation_constraints,
)
from obify.planning.development.pipeline.context import (
    DevelopmentChainContext,
    StageResult,
)
from obify.planning.development.pipeline.runner import ROLE_AGENT_SPECS
from obify.planning.development.pipeline.runner import run_development_stage
from obify.planning.development.pipeline.artifacts import write_stage_artifact
from obify.planning.development.models import StoryDevelopmentRequest


def _context(**request_overrides) -> DevelopmentChainContext:
    request = StoryDevelopmentRequest(
        path=Path("story.md"),
        frontmatter={},
        title="A Documentary",
        body="Source story.",
        **request_overrides,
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


def test_presentation_director_fallback_prefers_channel_presentation():
    artifact = run(
        _context(
            channel_presentation={
                "template_family": "news",
                "style_pack": "news_editorial",
            }
        ),
        PlanningSettings(
            presentation=PresentationPlanningSettings(
                template_family="documentary",
                style_pack="documentary_editorial",
            )
        ),
    )

    assert artifact.data["treatment"]["template_family"] == "news"
    assert artifact.data["treatment"]["style_pack"] == "news_editorial"


def test_presentation_director_constraints_expose_pattern_semantics():
    constraints = presentation_constraints("news")
    presentation = constraints

    assert "pattern_variants" in presentation
    assert "pattern_purposes" in presentation
    assert "pattern_asset_kinds" in presentation
    assert "headline_card" in presentation["pattern_variants"]
    assert presentation["pattern_purposes"]["headline_card"]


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


def test_presentation_director_repairs_unknown_style_pack():
    artifact = _artifact()
    artifact.data["treatment"]["style_pack"] = "documentary"

    normalized = normalize_artifact(artifact, _context())

    assert normalized.data["treatment"]["style_pack"] == "documentary_editorial"


def test_presentation_director_repairs_unknown_template_family():
    artifact = _artifact()
    artifact.data["treatment"]["template_family"] = "cinematic"
    artifact.data["treatment"]["style_pack"] = "cinematic"

    normalized = normalize_artifact(artifact, _context())

    assert normalized.data["treatment"]["template_family"] == "documentary"
    assert normalized.data["treatment"]["style_pack"] == "documentary_editorial"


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


def test_presentation_director_accepts_voiceover_anchored_events():
    artifact = _artifact()
    artifact.data["scenes"][1]["events"] = [
        {
            "id": "scene-02-event-01",
            "anchor": "seventy coins",
            "component": "data_moment",
            "variant": "detail",
            "placement": "top_right",
            "weight": "normal",
            "props": {"label": "Seventy coins", "value": "70"},
        }
    ]

    normalized = normalize_artifact(artifact, _context())

    assert normalized.data["scenes"][1]["events"][0]["anchor"] == "seventy coins"
    assert normalized.data["scenes"][1]["events"][0]["component"] == "data_moment"
    assert normalized.data["scenes"][1]["events"][0]["variant"] == "detail"
    assert normalized.data["scenes"][1]["events"][0]["placement"] == "top_right"
    assert normalized.data["scenes"][1]["events"][0]["weight"] == "normal"


def test_presentation_director_accepts_multiple_voiceover_anchored_events_per_scene():
    artifact = _artifact()
    artifact.data["scenes"][1]["events"] = [
        {
            "id": "scene-02-event-01",
            "anchor": "seventy coins",
            "component": "data_moment",
            "props": {"label": "Seventy coins", "value": "70"},
        },
        {
            "id": "scene-02-event-02",
            "anchor": "the hour arrived",
            "component": "kinetic_quote",
            "props": {"quote": "the hour arrived"},
        },
    ]

    normalized = normalize_artifact(artifact, _context())

    assert [event["id"] for event in normalized.data["scenes"][1]["events"]] == [
        "scene-02-event-01",
        "scene-02-event-02",
    ]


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


def test_presentation_director_recovers_non_object_scene_props():
    artifact = _artifact()
    artifact.data["scenes"][0] = {
        "scene_id": "scene-01",
        "pattern": "kinetic_quote",
        "intensity": "medium",
        "props": "quote should have been an object",
    }

    normalized = normalize_artifact(artifact, _context())

    assert normalized.data["scenes"][0]["pattern"] == "full_frame_visual"
    assert normalized.data["scenes"][0]["props"] == {}


def test_presentation_director_discards_malformed_optional_event_props():
    artifact = _artifact()
    artifact.data["scenes"][1]["events"] = [
        {
            "id": "scene-02-event-01",
            "anchor": "the hour arrived",
            "component": "kinetic_quote",
            "props": "quote should have been an object",
        }
    ]

    normalized = normalize_artifact(artifact, _context())

    assert "events" not in normalized.data["scenes"][1]


def test_presentation_director_rejects_renderer_specific_event_fields():
    artifact = _artifact()
    artifact.data["scenes"][1]["events"] = [
        {
            "id": "scene-02-event-01",
            "anchor": "the hour arrived",
            "component": "timeline_beat",
            "from": 90,
        }
    ]

    with pytest.raises(RoleAgentError, match="unsupported fields: from"):
        normalize_artifact(artifact, _context())


def test_presentation_director_rejects_authored_event_duration() -> None:
    artifact = _artifact()
    artifact.data["scenes"][1]["events"] = [
        {
            "id": "scene-02-event-01",
            "anchor": "the hour arrived",
            "component": "kinetic_quote",
            "duration_sec": 3.0,
            "props": {"quote": "the hour arrived"},
        }
    ]

    with pytest.raises(RoleAgentError, match="unsupported fields: duration_sec"):
        normalize_artifact(artifact, _context())


def test_presentation_director_discards_long_event_anchor():
    artifact = _artifact()
    artifact.data["scenes"][1]["events"] = [
        {
            "id": "scene-02-event-01",
            "anchor": "this anchor is much too long to resolve reliably from voiceover",
            "component": "kinetic_quote",
            "props": {"quote": "too long"},
        }
    ]

    normalized = normalize_artifact(artifact, _context())

    assert "events" not in normalized.data["scenes"][1]


def test_presentation_director_preserves_punctuation_event_anchor():
    artifact = _artifact()
    artifact.data["scenes"][1]["events"] = [
        {
            "id": "scene-02-event-01",
            "anchor": '"Judas was there?"',
            "component": "kinetic_quote",
            "props": {"quote": "Judas was there?"},
        }
    ]

    normalized = normalize_artifact(artifact, _context())

    assert normalized.data["scenes"][1]["events"][0]["anchor"] == '"Judas was there?"'


def test_presentation_director_preserves_punctuation_only_event_anchor():
    artifact = _artifact()
    artifact.data["scenes"][1]["events"] = [
        {
            "id": "scene-02-event-01",
            "anchor": "?",
            "component": "kinetic_quote",
            "props": {"quote": "Judas was there"},
        }
    ]

    normalized = normalize_artifact(artifact, _context())

    assert normalized.data["scenes"][1]["events"][0]["anchor"] == "?"


def test_presentation_director_preserves_top_level_event_anchor_punctuation():
    artifact = _artifact(
        events=[
            {
                "id": "episode-event-01",
                "scene_id": "scene-02",
                "anchor": "What changed?",
                "component": "kinetic_quote",
                "props": {"quote": "What changed?"},
            }
        ]
    )

    normalized = normalize_artifact(artifact, _context())

    assert normalized.data["events"][0]["trigger"]["phrase"] == "What changed?"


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
    agent_input = json.loads(payload["input"])

    assert payload["stage"] == "presentation_director"
    presentation = agent_input["production_constraints"]["presentation"]
    assert "documentary_editorial" in presentation["style_packs"]
    assert "timeline_beat" in presentation["scene_patterns"]
    assert "kinetic_quote" in payload["input"]
    assert '"required":true' in payload["input"]


def test_presentation_director_prompt_guides_voiceover_event_anchors():
    payload = build_stage_agent_input(
        "presentation_director",
        _context(),
        PlanningSettings(),
    )

    assert "scene.events" in payload["system"]
    assert "anchor copied exactly from that scene's voiceover" in payload["system"]
    assert "2-6 words preferred, 8 words maximum" in payload["system"]
    assert "preserving punctuation and quotation marks" in payload["system"]
    assert "The event count is editorial" in payload["system"]
    assert "choose semantic overlay direction: variant, placement, and weight" in payload["system"]
    assert "right_rail for evidence" in payload["system"]
    assert "top_right for data" in payload["system"]
    assert "Use strong/climax sparingly" in payload["system"]
    assert "base pattern for the whole-scene visual bed" in payload["system"]
    assert "Do not invent content" in payload["system"]
    expected_event = json.loads(payload["input"])["task"]["expected_response"]["data"]["scenes"][0]["events"][0]
    assert expected_event["anchor"] == "value"
    assert expected_event["placement"] == "lower_left|lower_right|center_low|right_rail|top_right|bottom_strip or null"
    assert expected_event["weight"] == "subtle|normal|strong|climax or null"
    assert '"duration_sec"' not in payload["input"]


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

    assert json.loads(payload["input"])["production_constraints"]["presentation"]["selected_template_family"] == "news"


def test_presentation_director_constraints_prefer_channel_catalog():
    payload = build_stage_agent_input(
        "presentation_director",
        _context(
            channel_presentation={
                "template_family": "news",
                "style_pack": "news_editorial",
            }
        ),
        PlanningSettings(),
    )

    assert json.loads(payload["input"])["production_constraints"]["presentation"]["selected_template_family"] == "news"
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


def test_targeted_presentation_stage_reuses_explicitly_allowed_stale_prefix(
    tmp_path: Path,
):
    story_path = tmp_path / "story.md"
    story_path.write_text("# Story", encoding="utf-8")
    cache_dir = tmp_path / "cache" / "development"
    for filename, stage, data in [
        ("01-producer.json", "producer", {}),
        ("02-story-editor.json", "story_editor", {}),
        ("03-scene-writer.json", "scene_writer", {"scenes": [{"id": "scene-01"}]}),
    ]:
        write_stage_artifact(
            cache_dir,
            filename,
            StageResult(
                stage=stage,
                summary=f"{stage} cached.",
                data={**data, "cache_version": "role-agent-development-v6"},
            ),
        )
    downstream = cache_dir / "05-visual-director.json"
    downstream.write_text("preserve me", encoding="utf-8")
    request = StoryDevelopmentRequest(
        path=story_path,
        frontmatter={},
        title="Story",
        body="Source story.",
    )

    artifact = run_development_stage(
        request,
        "presentation_director",
        settings=PlanningSettings(
            development=DevelopmentSettings(allow_deterministic_fallback=True)
        ),
        allow_stale_prefix=True,
    )

    assert artifact.stage == "presentation_director"
    assert (cache_dir / "04-presentation-director.json").exists()
    assert downstream.read_text(encoding="utf-8") == "preserve me"
