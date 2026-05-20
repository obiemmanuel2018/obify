from pathlib import Path

import json
import yaml

from obify.core.settings import PlanningSettings
from obify.planning import (
    build_planning_context,
    build_production_plan,
    planner_for_mode,
    write_plan_json,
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

Motion:
Slow push toward the empty throne.

Music:
Sparse, tense strings.

SFX:
Low room tone, distant footsteps.
""",
        encoding="utf-8",
    )


def test_build_production_plan_from_script_and_project_config(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)

    plan = build_production_plan(video, planner="deterministic")

    assert plan.version == 1
    assert plan.title == "Episode 01"
    assert plan.slug == "episode-01"
    assert plan.source_script == "script.md"
    assert len(plan.scenes) == 1
    scene = plan.scenes[0]
    assert scene.id == "scene-01"
    assert scene.voiceover.output == "assets/voiceover/scene-01.mp3"
    assert scene.voiceover.provider == "elevenlabs"
    assert scene.voiceover.model == "eleven_multilingual_v2"
    assert scene.still.output == "assets/stills/scene-01.png"
    assert scene.still.provider == "fal"
    assert scene.motion.output == "assets/motion/scene-01.mp4"
    assert scene.motion.source == "assets/stills/scene-01.png"
    assert scene.motion.model == "fal-ai/kling-video/v2.1/master/image-to-video"
    assert scene.music.output == "assets/music/scene-01.mp3"
    assert scene.sfx.output == "assets/sfx/scene-01.mp3"
    assert plan.metadata["planner_mode"] == "deterministic"


def test_planner_contract_runs_deterministic_planner(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    context = build_planning_context(video)

    plan = planner_for_mode("deterministic").plan(context)

    assert plan.title == "Episode 01"
    assert plan.metadata["planner_mode"] == "deterministic"


def test_intelligent_planner_mode_can_fallback_to_deterministic(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)

    plan = build_production_plan(
        video,
        planner="intelligent",
        planning_settings=PlanningSettings(api_key_env="MISSING_OBIFY_TEST_KEY"),
    )

    assert plan.metadata["planner_mode"] == "deterministic"
    assert plan.metadata["requested_planner"] == "intelligent"


def test_write_plan_json_drops_none_values(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    plan = build_production_plan(video, planner="deterministic")
    path = video / "cache" / "planning" / "plan.json"

    write_plan_json(plan, path)

    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["title"] == "Episode 01"
    assert data["scenes"][0]["voiceover"]["output"] == "assets/voiceover/scene-01.mp3"
    assert "source" not in data["scenes"][0]["voiceover"]


def test_build_production_plan_accepts_relative_video_path(monkeypatch, tmp_path: Path):
    root = tmp_path / "workspace"
    video = root / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    monkeypatch.chdir(root)

    plan = build_production_plan(
        Path("channels") / "the-footnoted" / "videos" / "episode-01",
        planner="deterministic",
    )

    assert plan.source_script == "script.md"
