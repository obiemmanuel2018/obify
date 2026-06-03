import json
from pathlib import Path

import pytest

from obify.core.settings import PlanningSettings
from obify.editorial import ProfileError, default_profile_registry, resolve_request_profiles
from obify.planning.development.agents.base import RoleSpec, build_role_agent_input
from obify.planning.development.agents.presentation_director.run import (
    SPEC as PRESENTATION_DIRECTOR_SPEC,
)
from obify.planning.development.models import ContentDevelopmentRequest, StoryDevelopmentRequest
from obify.planning.development.assembly.assembler import assemble_developed_script
from obify.planning.development.pipeline.context import DevelopmentChainContext, StageResult
from obify.planning.development.renderer import render_developed_script
from obify.planning.script import parse_script
from obify.planning.development.story import parse_story
from obify.services.scripts import with_channel_context


def test_story_development_request_remains_compatibility_alias():
    assert StoryDevelopmentRequest is ContentDevelopmentRequest


def test_story_parser_defaults_to_documentary_long_form_profile():
    request = parse_story("# A Story\n\nThe source body.", path=Path("story.md"))

    assert request.content_mode == "documentary"
    assert request.format_profile == "long_form_narrative"
    content, format_profile = resolve_request_profiles(request)
    assert content.presentation_catalog == "documentary"
    assert format_profile.structure[0] == "hook"


def test_story_parser_reads_general_content_fields():
    request = parse_story(
        """---
content_mode: news
format_profile: reported_update
topic: Current development
reporting_cutoff: 2026-06-02T12:00:00+01:00
metadata:
  desk: general
---
# News Update

Reported source material.
""",
        path=Path("story.md"),
    )

    assert request.content_mode == "news"
    assert request.format_profile == "reported_update"
    assert request.topic == "Current development"
    assert request.reporting_cutoff == "2026-06-02T12:00:00+01:00"
    assert request.metadata == {"desk": "general"}
    content, _ = resolve_request_profiles(request)
    assert content.research_policy == "required"
    assert content.presentation_catalog == "news"


def test_channel_content_defaults_apply_when_story_omits_profiles(tmp_path):
    channel = tmp_path / "channels" / "news-desk"
    video = channel / "videos" / "episode-01"
    video.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        """name: News Desk
content:
  mode: news
  default_format: reported_update
""",
        encoding="utf-8",
    )
    story = video / "story.md"
    story.write_text(
        """---
title: News Update
reporting_cutoff: 2026-06-03T12:00:00+01:00
---

Reported source material.
""",
        encoding="utf-8",
    )

    request = with_channel_context(parse_story(story.read_text(encoding="utf-8"), path=story))

    assert request.content_mode == "news"
    assert request.format_profile == "reported_update"
    assert request.channel_name == "News Desk"


def test_story_frontmatter_overrides_channel_content_defaults(tmp_path):
    channel = tmp_path / "channels" / "news-desk"
    video = channel / "videos" / "episode-01"
    video.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        """content:
  mode: news
  default_format: reported_update
""",
        encoding="utf-8",
    )
    story = video / "story.md"
    story.write_text(
        """---
title: Explainer
content_mode: documentary
format_profile: explainer
---

Background source material.
""",
        encoding="utf-8",
    )

    request = with_channel_context(parse_story(story.read_text(encoding="utf-8"), path=story))

    assert request.content_mode == "documentary"
    assert request.format_profile == "explainer"


def test_news_profile_requires_reporting_cutoff():
    request = ContentDevelopmentRequest(
        path=Path("story.md"),
        frontmatter={},
        title="News Update",
        body="Reported source material.",
        content_mode="news",
        format_profile="reported_update",
    )

    with pytest.raises(ProfileError, match="requires reporting_cutoff"):
        resolve_request_profiles(request)


def test_profile_registry_rejects_unknown_profiles():
    registry = default_profile_registry()

    with pytest.raises(ProfileError, match="unknown content profile"):
        registry.content("unknown")
    with pytest.raises(ProfileError, match="unknown format profile"):
        registry.format("unknown")


def test_role_agent_input_includes_general_content_context():
    request = ContentDevelopmentRequest(
        path=Path("story.md"),
        frontmatter={},
        title="News Update",
        body="Reported source material.",
        content_mode="news",
        format_profile="reported_update",
        topic="Current development",
        reporting_cutoff="2026-06-02T12:00:00+01:00",
        metadata={"desk": "general"},
    )

    agent_input = build_role_agent_input(
        RoleSpec(role="producer", title="Producer", instructions="Prepare a brief."),
        DevelopmentChainContext(request=request),
        PlanningSettings(),
    )

    payload = json.loads(agent_input["input"])
    assert payload["content"]["mode"] == "news"
    assert payload["content"]["format_profile"] == "reported_update"
    assert payload["content"]["reporting_cutoff"] == "2026-06-02T12:00:00+01:00"


def test_news_role_agent_inputs_receive_role_specific_dossier_context():
    request = _news_request()

    producer = _payload("producer", request)
    visual = _payload("visual_director", request)
    sound = _payload("sound_music_designer", request)

    assert "sources" in producer["research_dossier"]
    assert "media_candidates" not in producer["research_dossier"]
    assert "media_candidates" not in visual["research_dossier"]
    assert "sources" not in visual["research_dossier"]
    assert "research_dossier" not in sound
    assert producer["editorial_policy"]["content_profile"]["verification_policy"] == "cited_claims"
    assert any("freshness" in item for item in producer["editorial_policy"]["role_guidance"])


def test_documentary_role_agent_policy_keeps_narrative_defaults():
    request = parse_story("# A Story\n\nThe source body.", path=Path("story.md"))

    payload = _payload("producer", request)

    assert payload["editorial_policy"]["content_profile"]["id"] == "documentary"
    assert payload["editorial_policy"]["content_profile"]["editorial_contract"] == "narrative"
    assert "research_dossier" not in payload


def test_news_presentation_director_receives_news_catalog_constraints():
    agent_input = build_role_agent_input(
        PRESENTATION_DIRECTOR_SPEC,
        DevelopmentChainContext(request=_news_request()),
        PlanningSettings(),
    )
    payload = json.loads(agent_input["input"])

    assert (
        payload["production_constraints"]["presentation"]["selected_template_family"]
        == "news"
    )


def test_assembled_news_script_preserves_scene_provenance():
    request = _news_request()
    context = DevelopmentChainContext(
        request=request,
        artifacts=(
            StageResult("producer", "ok", {}),
            StageResult("story_editor", "ok", {}),
            StageResult(
                "scene_writer",
                "ok",
                {
                    "scenes": [
                        {
                            "id": "scene_01",
                            "title": "Confirmed Update",
                            "voiceover": "The update was confirmed.",
                            "duration_target": "8s",
                            "source_beat_id": "beat_01",
                            "source_anchor": "Official report",
                            "claim_ids": ["claim_01"],
                            "source_ids": ["source_01"],
                        }
                    ]
                },
            ),
            StageResult("presentation_director", "ok", {}),
            StageResult(
                "visual_director",
                "ok",
                {
                    "visuals": [
                        {
                            "scene_id": "scene_01",
                            "clips": [{"type": "still", "prompt": "A factual visual."}],
                        }
                    ]
                },
            ),
            StageResult("sound_music_designer", "ok", {}),
        ),
    )

    script = assemble_developed_script(context)

    assert script.frontmatter["content_mode"] == "news"
    assert script.frontmatter["format_profile"] == "reported_update"
    assert script.frontmatter["reporting_cutoff"] == "2026-06-02T12:00:00+01:00"
    assert script.frontmatter["scene_provenance"]["scene_01"]["claim_ids"] == ["claim_01"]
    assert script.scenes[0].metadata["source_ids"] == ["source_01"]
    rendered = parse_script(render_developed_script(script))
    assert rendered.frontmatter["scene_provenance"]["scene_01"]["source_ids"] == ["source_01"]


def _payload(role: str, request: ContentDevelopmentRequest) -> dict:
    agent_input = build_role_agent_input(
        RoleSpec(role=role, title=role, instructions="Prepare the stage."),
        DevelopmentChainContext(request=request),
        PlanningSettings(),
    )
    return json.loads(agent_input["input"])


def _news_request() -> ContentDevelopmentRequest:
    return ContentDevelopmentRequest(
        path=Path("story.md"),
        frontmatter={},
        title="News Update",
        body="Reported source material.",
        content_mode="news",
        format_profile="reported_update",
        reporting_cutoff="2026-06-02T12:00:00+01:00",
        research_dossier={
            "version": 1,
            "report": "A cited report.",
            "sources": [{"id": "source_01", "url": "https://example.com/report"}],
            "claims": [{"id": "claim_01", "text": "The update was confirmed."}],
            "quotes": [],
            "media_candidates": [{"id": "media_01", "url": "https://example.com/image.jpg"}],
            "open_questions": [],
            "conflicts": [],
        },
    )
