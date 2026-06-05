import json
from dataclasses import replace
from pathlib import Path

import pytest

from obify.core.settings import PlanningSettings
from obify.editorial import (
    ProfileError,
    default_profile_registry,
    resolve_character_policy,
    resolve_request_profiles,
)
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
from obify.research import ResearchClaim, ResearchDossier, ResearchRequest, ResearchSource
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


def test_storytelling_profile_uses_storytelling_presentation_catalog():
    request = ContentDevelopmentRequest(
        path=Path("story.md"),
        frontmatter={},
        title="Story",
        body="Source material.",
        content_mode="storytelling",
        format_profile="long_form_narrative",
    )

    content, _ = resolve_request_profiles(request)

    assert content.presentation_catalog == "storytelling"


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


def test_channel_context_loads_cached_research_dossier(tmp_path):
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
reporting_cutoff: 2026-06-03T12:00:00Z
---

Reported source material.
""",
        encoding="utf-8",
    )
    dossier = ResearchDossier(
        version=1,
        request=ResearchRequest(
            query="News Update",
            content_path=story,
            reporting_cutoff="2026-06-03T12:00:00Z",
        ),
        report="A cited report.",
        sources=(
            ResearchSource(
                id="source_01",
                url="https://example.com/report",
                title="Official report",
                source_type="primary",
            ),
        ),
        claims=(
            ResearchClaim(
                id="claim_01",
                text="The update was confirmed.",
                source_ids=("source_01",),
                status="supported",
                confidence="high",
            ),
        ),
    )
    cache = video / "cache" / "research"
    cache.mkdir(parents=True)
    (cache / "dossier.json").write_text(
        json.dumps(dossier.to_dict()),
        encoding="utf-8",
    )

    request = with_channel_context(parse_story(story.read_text(encoding="utf-8"), path=story))

    assert request.research_dossier is not None
    assert request.research_dossier["claims"][0]["id"] == "claim_01"
    assert request.research_dossier["sources"][0]["id"] == "source_01"


def test_story_frontmatter_research_dossier_wins_over_cached_dossier(tmp_path):
    video = tmp_path / "episode-01"
    video.mkdir()
    story = video / "story.md"
    story.write_text(
        """---
title: News Update
research_dossier:
  version: 1
  report: Inline report.
---

Reported source material.
""",
        encoding="utf-8",
    )
    cache = video / "cache" / "research"
    cache.mkdir(parents=True)
    (cache / "dossier.json").write_text(
        json.dumps(
            {
                "version": 1,
                "request": {"query": "Cached", "content_path": str(story)},
                "report": "Cached report.",
            }
        ),
        encoding="utf-8",
    )

    request = with_channel_context(parse_story(story.read_text(encoding="utf-8"), path=story))

    assert request.research_dossier == {"version": 1, "report": "Inline report."}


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


def test_character_policy_defaults_follow_content_profile():
    assert resolve_character_policy(_news_request()) == "disabled"
    assert (
        resolve_character_policy(
            ContentDevelopmentRequest(
                path=Path("story.md"),
                frontmatter={},
                title="Story",
                body="Source material.",
                content_mode="storytelling",
                format_profile="long_form_narrative",
            )
        )
        == "required"
    )
    assert (
        resolve_character_policy(
            ContentDevelopmentRequest(
                path=Path("story.md"),
                frontmatter={},
                title="Documentary",
                body="Source material.",
                content_mode="documentary",
                format_profile="explainer",
            )
        )
        == "allowed"
    )


def test_channel_character_policy_override_applies(tmp_path):
    channel = tmp_path / "channels" / "news-desk"
    video = channel / "videos" / "episode-01"
    video.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        """name: News Desk
content:
  mode: news
  default_format: reported_update
  character_policy: presenter_only
""",
        encoding="utf-8",
    )
    story = video / "story.md"
    story.write_text(
        """---
title: News Update
reporting_cutoff: 2026-06-03T12:00:00Z
---

Reported source material.
""",
        encoding="utf-8",
    )

    request = with_channel_context(parse_story(story.read_text(encoding="utf-8"), path=story))

    assert request.character_policy == "presenter_only"
    assert resolve_character_policy(request) == "presenter_only"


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


def test_scene_writer_locked_story_editor_context_filters_unknown_research_ids():
    request = _news_request()
    context = DevelopmentChainContext(
        request=request,
        artifacts=(
            StageResult(
                "story_editor",
                "ok",
                {
                    "narrative_beats": [
                        {
                            "id": "beat_01",
                            "claim_ids": ["claim_01", "C1"],
                            "source_ids": ["source_01", "producer_locked_artifact"],
                            "quote_ids": ["quote_missing"],
                        }
                    ],
                    "editorial_contract": {
                        "confirmed_claim_ids": ["claim_01", "C1"],
                        "unverified_claim_ids": ["U1"],
                    },
                },
            ),
        ),
    )

    agent_input = build_role_agent_input(
        RoleSpec(role="scene_writer", title="Scene Writer", instructions="Write scenes."),
        context,
        PlanningSettings(),
    )
    payload = json.loads(agent_input["input"])
    story_editor = payload["locked_artifacts"][0]["data"]

    assert story_editor["narrative_beats"][0]["claim_ids"] == ["claim_01"]
    assert story_editor["narrative_beats"][0]["source_ids"] == ["source_01"]
    assert story_editor["narrative_beats"][0]["quote_ids"] == []
    assert story_editor["editorial_contract"]["confirmed_claim_ids"] == ["claim_01"]
    assert story_editor["editorial_contract"]["unverified_claim_ids"] == []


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


def test_assembled_news_script_drops_agent_character_references():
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
                            "characters": ["Narrator", "Market Analyst"],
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
                    ],
                    "characters": [
                        {
                            "id": "Narrator",
                            "description": "Invented news narrator.",
                            "prompt": "Reference portrait for a narrator.",
                        }
                    ],
                },
            ),
            StageResult("sound_music_designer", "ok", {}),
        ),
    )

    script = assemble_developed_script(context)

    assert script.characters == ()
    assert script.scenes[0].characters == ()


def test_character_policy_override_allows_news_presenter_references():
    request = replace(_news_request(), character_policy="presenter_only")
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
                            "characters": ["Ledger Presenter"],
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
                    ],
                    "characters": [
                        {
                            "id": "Ledger Presenter",
                            "description": "Recurring channel presenter.",
                            "prompt": "Reference portrait for the recurring channel presenter.",
                        }
                    ],
                },
            ),
            StageResult("sound_music_designer", "ok", {}),
        ),
    )

    script = assemble_developed_script(context)

    assert script.characters[0].id == "Ledger Presenter"
    assert script.scenes[0].characters == ("Ledger Presenter",)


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
