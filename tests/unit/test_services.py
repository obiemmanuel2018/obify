from pathlib import Path

import pytest
import yaml

from obify.core.settings import PlanningSettings, Settings
from obify.planning.development import StoryDevelopmentAgentError
from obify.services import (
    build_plan,
    compile_manifest,
    develop_script,
    resolve_story_path,
    resolve_video_path,
    validate_project_script,
)


def _write_script_project(video: Path) -> None:
    channel = video.parents[1]
    channel.mkdir(parents=True, exist_ok=True)
    (channel / "channel.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "The Footnoted",
                "defaults": {
                    "generation": {
                        "defaults": {
                            "voiceover": {"provider": "fake", "model": "voice"},
                            "stills": {"provider": "fake", "model": "image"},
                            "motion": {"provider": "fake", "model": "motion"},
                        },
                    },
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    video.mkdir(parents=True, exist_ok=True)
    (video / "obify.yaml").write_text(
        yaml.safe_dump({"title": "Episode 04", "slug": "episode-04"}, sort_keys=False),
        encoding="utf-8",
    )
    (video / "script.md").write_text(
        """---
title: Widow of Zarephath
---

## Scene 01: The Gate
Duration: 10s

Characters:
widow-of-zarephath

Voiceover:
At the gate, she picked up two sticks.

Visual:
A widow at an ancient city gate.

Motion:
Slow push toward her hand.
""",
        encoding="utf-8",
    )


def test_services_resolve_episode_slug_from_content_root(tmp_path: Path):
    content_root = tmp_path / "content"
    video = content_root / "channels" / "the-footnoted" / "videos" / "episode-04"
    video.mkdir(parents=True)
    (video / "story.md").write_text("Story body.", encoding="utf-8")
    settings = Settings(content_root=content_root)

    assert resolve_video_path(Path("episode-04"), settings) == video
    assert resolve_story_path(Path("episode-04"), settings) == video / "story.md"


def test_script_development_service_writes_script(tmp_path: Path, monkeypatch):
    from obify.planning.development import develop_story

    class FakeStoryDevelopmentAgent:
        def __init__(self, settings):
            self.settings = settings

        def develop(self, request):
            return develop_story(request)

    monkeypatch.setattr(
        "obify.services.scripts.LangChainStoryDevelopmentAgent",
        FakeStoryDevelopmentAgent,
    )
    story = tmp_path / "story.md"
    story.write_text(
        """---
title: The Gate
---

A woman stood at the gate with two sticks and one final decision.
""",
        encoding="utf-8",
    )

    result = develop_script(
        story,
        settings=Settings(planning=PlanningSettings(provider="openai", model="test-model")),
    )

    assert result.wrote
    assert result.output_path == tmp_path / "script.md"
    assert result.document.title == "The Gate"
    assert result.document.frontmatter["generated_by"] == "openai:test-model"
    assert result.document.scenes
    assert not result.errors
    assert result.output_path.exists()


def test_script_development_service_does_not_fallback_to_deterministic(tmp_path: Path, monkeypatch):
    class FailingStoryDevelopmentAgent:
        def __init__(self, settings):
            self.settings = settings

        def develop(self, request):
            raise StoryDevelopmentAgentError("agent failed")

    monkeypatch.setattr(
        "obify.services.scripts.LangChainStoryDevelopmentAgent",
        FailingStoryDevelopmentAgent,
    )
    story = tmp_path / "story.md"
    story.write_text("---\ntitle: No Fallback\n---\n\nA story.", encoding="utf-8")
    settings = Settings(planning=PlanningSettings(fallback="deterministic"))

    with pytest.raises(StoryDevelopmentAgentError, match="agent failed"):
        develop_script(story, settings=settings)

    assert not (tmp_path / "script.md").exists()


def test_script_validation_plan_and_manifest_services(tmp_path: Path):
    video = tmp_path / "content" / "channels" / "the-footnoted" / "videos" / "episode-04"
    _write_script_project(video)
    settings = Settings(content_root=tmp_path / "content")

    validation = validate_project_script(Path("episode-04"), settings=settings)
    assert validation.ok
    assert validation.document.title == "Widow of Zarephath"

    plan_result = build_plan(Path("episode-04"), settings=settings)
    assert plan_result.wrote
    assert plan_result.output_path.exists()
    assert plan_result.plan.title == "Episode 04"

    manifest_result = compile_manifest(Path("episode-04"), settings=settings, force=True)
    assert manifest_result.wrote
    assert manifest_result.output_path.exists()
    assert manifest_result.manifest.title == "Episode 04"
