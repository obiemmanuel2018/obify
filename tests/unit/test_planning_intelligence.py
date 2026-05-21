from pathlib import Path

import yaml
import pytest

from obify.planning import (
    IntelligenceValidationError,
    build_planning_context,
    intelligence_result_from_dict,
    production_plan_from_intelligence,
    validate_intelligence_result,
)


def _write_project(video: Path) -> None:
    channel = video.parents[1]
    channel.mkdir(parents=True, exist_ok=True)
    (channel / "channel.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "The Footnoted",
                "defaults": {
                    "generation": {
                        "defaults": {
                            "voiceover": {
                                "provider": "elevenlabs",
                                "model": "eleven_multilingual_v2",
                            },
                            "stills": {"provider": "fal", "model": "fal-ai/flux/schnell"},
                            "motion": {
                                "provider": "fal",
                                "model": "fal-ai/kling-video/v2.1/master/image-to-video",
                            },
                            "music": {"provider": "elevenlabs_music", "model": "music_v1"},
                            "sfx": {
                                "provider": "elevenlabs_sfx",
                                "model": "eleven_text_to_sound_v2",
                            },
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
        yaml.safe_dump({"title": "Episode 01", "slug": "episode-01"}, sort_keys=False),
        encoding="utf-8",
    )
    (video / "script.md").write_text(
        """---
title: Shiphrah and Puah
---

## Scene 01: Cold Open
duration: 25s

Voiceover:
The king thought fear would be enough.

Visual:
A dark royal court, torchlight, tense atmosphere.
""",
        encoding="utf-8",
    )


def _valid_result() -> dict:
    return {
        "title": "Directed Episode 01",
        "slug": "directed-episode-01",
        "production_style": "cinematic docudrama with restrained tension",
        "metadata": {
            "provider": "openai",
            "model": "planning-model",
        },
        "characters": [
            {
                "id": "shiphrah",
                "name": "Shiphrah",
                "role": "Hebrew midwife",
                "description": "Resolute Hebrew midwife with a calm presence.",
                "visual_traits": {
                    "hair": "dark braided hair",
                    "wardrobe": "simple earth-toned linen",
                },
                "reference_prompt": "Character reference portrait of Shiphrah.",
                "lock_strength": "high",
            }
        ],
        "scenes": [
            {
                "id": "scene-01",
                "title": "Cold Open",
                "duration": "25s",
                "characters": ["shiphrah"],
                "voiceover": {
                    "text": "The king thought fear would be enough.",
                },
                "still": {
                    "prompt": "A dark royal court, torchlight, tense atmosphere.",
                },
                "motion": {
                    "prompt": "Slow push toward the empty throne.",
                },
                "music": {
                    "prompt": "Sparse tense strings under narration.",
                },
                "sfx": {
                    "prompt": "Low room tone and distant footsteps.",
                    "duration": "25s",
                },
                "notes": "Hold visual restraint.",
                "continuity": "Keep the throne empty.",
            }
        ],
    }


def test_intelligence_result_converts_to_production_plan(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    context = build_planning_context(video)
    result = intelligence_result_from_dict(_valid_result())

    plan = production_plan_from_intelligence(context, result)

    assert plan.title == "Directed Episode 01"
    assert plan.slug == "directed-episode-01"
    assert plan.metadata["planner_mode"] == "intelligent"
    assert plan.metadata["production_style"] == "cinematic docudrama with restrained tension"
    scene = plan.scenes[0]
    assert scene.id == "scene-01"
    assert scene.characters == ("shiphrah",)
    assert scene.voiceover.output == "assets/voiceover/scene-01.mp3"
    assert scene.voiceover.text == "The king thought fear would be enough."
    assert scene.voiceover.provider == "elevenlabs"
    assert scene.still.output == "assets/stills/scene-01.png"
    assert scene.motion.source == "assets/stills/scene-01.png"
    assert scene.motion.model == "fal-ai/kling-video/v2.1/master/image-to-video"
    assert scene.music.output == "assets/music/scene-01.mp3"
    assert scene.sfx.duration == "25s"
    assert "Keep the throne empty." in scene.notes


def test_intelligence_registry_from_top_level_characters(tmp_path: Path):
    from obify.core.characters import load_character_registry
    from obify.planning import write_character_registry_from_intelligence

    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    context = build_planning_context(video)
    result = intelligence_result_from_dict(_valid_result())

    path = write_character_registry_from_intelligence(context, result)
    registry = load_character_registry(video)

    assert path == video / "inputs" / "references" / "characters.yaml"
    character = registry.by_id()["shiphrah"]
    assert character.name == "Shiphrah"
    assert character.description == "Resolute Hebrew midwife with a calm presence."
    assert character.prompt == "Character reference portrait of Shiphrah."
    assert character.visual_traits["hair"] == "dark braided hair"
    assert character.lock_strength == "high"
    assert character.approved is False


def test_intelligence_validation_rejects_scene_identity_changes(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    context = build_planning_context(video)
    data = _valid_result()
    data["scenes"][0]["id"] = "invented-scene"
    result = intelligence_result_from_dict(data)

    issues = validate_intelligence_result(context, result)

    assert any("missing intelligence for scene 'scene-01'" in issue.message for issue in issues)
    assert any("unknown scene id 'invented-scene'" in issue.message for issue in issues)


def test_intelligence_conversion_rejects_missing_required_asset_direction(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    context = build_planning_context(video)
    data = _valid_result()
    data["scenes"][0]["still"] = {"prompt": ""}
    result = intelligence_result_from_dict(data)

    with pytest.raises(IntelligenceValidationError, match="still prompt is required"):
        production_plan_from_intelligence(context, result)


def test_intelligence_validation_rejects_invalid_duration(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    context = build_planning_context(video)
    data = _valid_result()
    data["scenes"][0]["duration"] = "eventually"
    result = intelligence_result_from_dict(data)

    issues = validate_intelligence_result(context, result)

    assert any("duration is unsupported" in issue.message for issue in issues)


def test_intelligence_validation_rejects_model_without_provider(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    context = build_planning_context(video)
    data = _valid_result()
    data["scenes"][0]["motion"]["model"] = "custom-model"
    result = intelligence_result_from_dict(data)

    issues = validate_intelligence_result(context, result)

    assert any("motion model override requires provider override" in issue.message for issue in issues)


def test_intelligence_validation_rejects_unknown_scene_character(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    context = build_planning_context(video)
    data = _valid_result()
    data["scenes"][0]["characters"] = ["puah"]
    result = intelligence_result_from_dict(data)

    issues = validate_intelligence_result(context, result)

    assert any("unknown character id 'puah'" in issue.message for issue in issues)


def test_intelligence_validation_rejects_invalid_character_id(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    context = build_planning_context(video)
    data = _valid_result()
    data["characters"][0]["id"] = "ShipHrah"
    data["scenes"][0]["characters"] = ["ShipHrah"]
    result = intelligence_result_from_dict(data)

    issues = validate_intelligence_result(context, result)

    assert any("lowercase-kebab-case" in issue.message for issue in issues)
