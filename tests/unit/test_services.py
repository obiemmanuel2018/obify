import json
from pathlib import Path

import pytest
import yaml

from obify.core.settings import PlanningSettings, Settings
from obify.planning.development import StoryDevelopmentAgentError
from obify.planning.development.models import DevelopedScene, DevelopedScript, SfxCue
from obify.services import (
    build_plan,
    compile_manifest,
    develop_script,
    inspect_render_readiness,
    resolve_story_path,
    resolve_video_path,
    validate_project_script,
)
from obify.services.scripts import stamp_script_generator


class _GenericStageProvider:
    def invoke_stage(self, agent_input, context):
        del context
        stage = agent_input["stage"]
        payloads = {
            "producer": {
                "stage": "producer",
                "summary": "Producer complete.",
                "data": {
                    "source_type": "story",
                    "content_type": "general",
                    "user_intent": "develop a narrated story",
                    "recommended_format": "narrated short",
                    "readiness": "ready",
                    "target_duration": "45s",
                    "target_word_count": 90,
                    "audience": "general viewers",
                    "tone": "clear",
                    "route": "enhance_then_script",
                    "production_goal": "Create a clear narrated production.",
                    "risk_level": "low",
                    "truth_sensitivity": "low",
                    "source_strengths": ["Clear central idea."],
                    "source_gaps": [],
                    "must_preserve": ["Preserve the source meaning."],
                    "development_strategy": {
                        "story_editor": "Create locked beats.",
                        "scene_writer": "Write scene narration.",
                        "visual_director": "Assign concrete visuals.",
                        "sound_music_designer": "Assign tasteful sound and music.",
                    },
                    "visual_constraints": ["Keep visuals readable."],
                    "audio_constraints": ["Keep voiceover clear."],
                    "editorial_priorities": ["Keep the story coherent."],
                },
            },
            "story_editor": {
                "stage": "story_editor",
                "summary": "Story edit complete.",
                "data": {
                    "enhanced_story": "A woman stood at the gate with two sticks and one final decision.",
                    "story_summary": "A woman faces a final decision at the gate.",
                    "core_promise": "Make the decision clear.",
                    "narrative_beats": [
                        {
                            "id": "beat_01",
                            "title": "At The Gate",
                            "summary": "A woman stood at the gate with two sticks and one final decision.",
                            "source_anchor": "A woman stood at the gate",
                            "emotional_state": "quiet tension",
                            "must_preserve": ["A woman stood at the gate."],
                            "visual_potential": "A woman at a gate.",
                        }
                    ],
                    "emotional_arc": [
                        {"beat_id": "beat_01", "emotion": "quiet tension", "intensity": 5, "purpose": "Open the choice."}
                    ],
                    "story_contract": {
                        "must_preserve": ["A woman stood at the gate."],
                        "allowed_inference": ["Simple atmosphere."],
                        "must_not_invent": ["Unsupported events."],
                    },
                    "truth_review": {
                        "verified_source_claims": ["A woman stood at the gate."],
                        "interpretive_framing": [],
                        "unsupported_or_risky_claims": [],
                    },
                    "scene_writing_guidance": {
                        "recommended_scene_count": 1,
                        "target_duration": "45s",
                        "target_word_count": 90,
                        "voiceover_style": "clear",
                        "emphasize": ["choice"],
                        "avoid": ["Unsupported events."],
                    },
                },
            },
            "scene_writer": {
                "stage": "scene_writer",
                "summary": "Scene written.",
                "data": {
                    "scenes": [
                        {
                            "id": "scene-01",
                            "title": "At The Gate",
                            "duration_target": "12s",
                            "characters": [],
                            "source_beat_id": "beat_01",
                            "source_anchor": "A woman stood at the gate",
                            "story_beat": "A woman stood at the gate with two sticks and one final decision.",
                            "purpose": "Open the decision.",
                            "voiceover": "At the gate, one final decision gathered around a woman and two sticks.",
                            "voiceover_direction": "calm and clear",
                            "word_count_target": 90,
                        }
                    ]
                },
            },
            "presentation_director": {
                "stage": "presentation_director",
                "summary": "Presentation selected.",
                "data": {
                    "version": 1,
                    "treatment": {
                        "template_family": "documentary",
                        "style_pack": "documentary_editorial",
                    },
                    "scenes": [
                        {
                            "scene_id": "scene-01",
                            "pattern": "full_frame_visual",
                            "intensity": "medium",
                        }
                    ],
                },
            },
            "visual_director": {
                "stage": "visual_director",
                "summary": "Visual assigned.",
                "data": {
                    "visuals": [
                        {
                            "scene_id": "scene-01",
                            "transition_in": "fade",
                            "clips": [
                                {
                                    "type": "still",
                                    "prompt": "A woman standing at a gate with two sticks, cinematic realism.",
                                    "anchor_text": "At the gate",
                                    "visual_intent": "Establish the choice.",
                                    "ken_burns": "hold",
                                    "fit": "cover",
                                }
                            ],
                        }
                    ],
                    "characters": [],
                },
            },
            "sound_music_designer": {
                "stage": "sound_music_designer",
                "summary": "Sound assigned.",
                "data": {
                    "sfx": [{"scene_id": "scene-01", "prompt": "Soft exterior room tone.", "anchor": "At the gate"}],
                    "music_arcs": [],
                },
            },
        }
        return {"output": json.dumps(payloads[stage])}


def test_stamp_script_generator_preserves_sfx_cues():
    script = DevelopedScript(
        title="Story",
        scenes=(DevelopedScene(id="scene-01", title="Scene", voiceover="Narration.", visual="Visual."),),
        sfx_cues=(
            SfxCue(
                id="sfx-01",
                prompt="Wind at the gate.",
                start_clip_id="scene-01-clip-01",
            ),
        ),
    )

    stamped = stamp_script_generator(script, PlanningSettings(provider="openai", model="gpt-5.5"))

    assert stamped.sfx_cues == script.sfx_cues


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


def test_hybrid_render_readiness_reports_missing_presentation_approval(
    tmp_path: Path,
    monkeypatch,
):
    video = tmp_path / "video"
    video.mkdir()
    (video / "assets" / "voiceover").mkdir(parents=True)
    (video / "assets" / "stills").mkdir(parents=True)
    (video / "assets" / "voiceover" / "vo.mp3").write_bytes(b"voice")
    (video / "assets" / "stills" / "img.png").write_bytes(b"image")
    (video / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Renderable",
                "slug": "renderable",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "scene-01",
                        "voiceover": "assets/voiceover/vo.mp3",
                        "visual": {"type": "still", "path": "assets/stills/img.png"},
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda path: 2.0)

    result = inspect_render_readiness(video, settings=Settings(), renderer="hybrid")

    assert not result.report.ok
    assert any("hybrid renderer requires approved presentation" in issue.message for issue in result.report.errors)


def test_script_development_service_writes_script(tmp_path: Path, monkeypatch):
    from obify.planning.development import develop_story

    class FakeStoryDevelopmentAgent:
        def __init__(self, settings):
            self.settings = settings

        def develop(self, request):
            return develop_story(request)

    monkeypatch.setattr(
        "obify.services.scripts.StoryDevelopmentService",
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
        settings=Settings(planning=PlanningSettings(provider="anthropic", model="test-model")),
    )

    assert result.wrote
    assert result.output_path == tmp_path / "script.md"
    assert result.document.title == "The Gate"
    assert result.document.frontmatter["generated_by"] == "anthropic:test-model"
    assert result.document.scenes
    assert not result.errors
    assert result.output_path.exists()


def test_script_development_service_uses_role_agent_pipeline_by_default(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(
        "obify.services.scripts.build_story_development_provider",
        lambda settings: _GenericStageProvider(),
    )
    story = tmp_path / "story.md"
    story.write_text(
        """---
title: Chain Service Story
---

A woman stood at the gate with two sticks and one final decision.
""",
        encoding="utf-8",
    )

    result = develop_script(
        story,
        settings=Settings(planning=PlanningSettings(provider="anthropic", model="test-model")),
    )

    artifact_dir = tmp_path / "cache" / "development"

    assert result.wrote
    assert result.output_path == tmp_path / "script.md"
    assert result.document.title == "Chain Service Story"
    assert result.document.frontmatter["development_method"] == "role_agent_pipeline"
    assert result.document.frontmatter["generated_by"] == "anthropic:test-model"
    assert result.document.scenes
    assert not result.errors
    assert result.output_path.exists()
    assert (artifact_dir / "07-script-assembly.json").exists()


def test_script_development_service_does_not_fallback_to_deterministic(tmp_path: Path, monkeypatch):
    class FailingStoryDevelopmentAgent:
        def __init__(self, settings):
            self.settings = settings

        def develop(self, request):
            raise StoryDevelopmentAgentError("agent failed")

    monkeypatch.setattr(
        "obify.services.scripts.StoryDevelopmentService",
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


def test_channel_announcement_inserts_voiceover_scene_with_configured_still(tmp_path: Path):
    content_root = tmp_path / "content"
    channel = content_root / "channels" / "the-footnoted"
    video = channel / "videos" / "episode-04"
    intent_image = channel / "assets" / "brand" / "intent.png"
    intent_image.parent.mkdir(parents=True, exist_ok=True)
    intent_image.write_bytes(b"image")
    video.mkdir(parents=True, exist_ok=True)
    (channel / "channel.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "The Footnoted",
                "opening": {
                        "channel_announcement": {
                            "enabled": True,
                            "ident_image_path": "assets/brand/intent.png",
                        }
                    },
                "defaults": {
                    "generation": {
                        "defaults": {
                            "voiceover": {"provider": "fake"},
                            "stills": {"provider": "fake"},
                        }
                    }
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (video / "obify.yaml").write_text(
        yaml.safe_dump({"title": "The Widow of Zarephath", "slug": "episode-04"}, sort_keys=False),
        encoding="utf-8",
    )
    (video / "script.md").write_text(
        """---
title: The Widow of Zarephath
channel_announcement:
  voiceover: This is The Footnoted, tracing the widow who gave from almost nothing.
---

## Scene 01: Hook

Voiceover:
Before the miracle, there was almost nothing left to give.

Visual:
A dry ancient city gate at the edge of famine.
""",
        encoding="utf-8",
    )

    settings = Settings(content_root=content_root)
    plan_result = build_plan(Path("episode-04"), settings=settings)
    manifest_result = compile_manifest(Path("episode-04"), settings=settings, force=True)
    manifest_data = yaml.safe_load(manifest_result.output_path.read_text(encoding="utf-8"))

    assert [scene.id for scene in plan_result.plan.scenes] == ["scene_01", "channel_announcement"]
    announcement = manifest_data["scenes"][1]
    assert announcement["voiceover"]["generation"]["text"].startswith("This is The Footnoted")
    assert announcement["visuals"][0]["type"] == "still"
    assert announcement["visuals"][0]["path"] == "../../assets/brand/intent.png"
