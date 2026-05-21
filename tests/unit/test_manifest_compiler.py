from pathlib import Path

import pytest
import yaml

from obify.core.manifest import load_manifest
from obify.planning import (
    ManifestCompileError,
    build_production_plan,
    load_plan_json,
    manifest_dict_from_plan,
    parse_duration_hint,
    write_manifest_from_plan,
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
                    "output": {
                        "resolution": "1920x1080",
                        "framerate": 30,
                        "format": "mp4",
                        "codec": "h264",
                        "style": "documentary",
                    },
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
characters: shiphrah, puah

Voiceover:
The king thought fear would be enough.

Voiceover Direction:
tone: serious, intimate
pause after: The king thought fear would be enough. 0.8s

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


def test_parse_duration_hint():
    assert parse_duration_hint("25s") == 25
    assert parse_duration_hint("1m 30s") == 90
    assert parse_duration_hint("2 minutes") == 120
    assert parse_duration_hint("4.5") == 4.5
    assert parse_duration_hint(None) is None


def test_manifest_dict_from_plan_compiles_generated_assets(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    plan = build_production_plan(video, planner="deterministic")

    data = manifest_dict_from_plan(plan)

    assert data["title"] == "Episode 01"
    assert data["output"]["style"] == "documentary"
    scene = data["scenes"][0]
    assert scene["characters"] == ["shiphrah", "puah"]
    assert scene["voiceover"]["type"] == "generated"
    assert scene["voiceover"]["generation"]["provider"] == "elevenlabs"
    assert "tone: serious" in scene["voiceover"]["generation"]["voiceover_direction"]
    assert scene["still"]["generation"]["provider"] == "fal"
    assert scene["still"]["characters"] == ["shiphrah", "puah"]
    assert scene["visual"]["type"] == "generated_motion"
    assert scene["visual"]["generation"]["model"] == "fal-ai/kling-video/v2.1/master/image-to-video"
    assert scene["visual"]["duration_sec"] == 25
    assert data["audio"]["music"][0]["generation"]["provider"] == "elevenlabs_music"
    assert data["audio"]["music"][0]["scene_id"] == "scene-01"
    assert data["audio"]["music"][0]["start_sec"] == 0
    assert data["audio"]["sound_effects"][0]["generation"]["provider"] == "elevenlabs_sfx"
    assert data["audio"]["sound_effects"][0]["scene_id"] == "scene-01"


def test_manifest_dict_from_plan_reuses_identical_scene_audio(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """---
title: Reused Audio
---

## Scene 01: First
duration: 10s

Voiceover:
First narration.

Visual:
First visual.

Music:
Sparse, tense strings.

SFX:
Low room tone.

## Scene 02: Second
duration: 10s

Voiceover:
Second narration.

Visual:
Second visual.

Music:
Sparse, tense strings.

SFX:
Low room tone.
""",
        encoding="utf-8",
    )
    plan = build_production_plan(video, planner="deterministic")

    data = manifest_dict_from_plan(plan)

    assert [cue["path"] for cue in data["audio"]["music"]] == [
        "assets/music/scene-01.mp3",
        "assets/music/scene-01.mp3",
    ]
    assert [cue["path"] for cue in data["audio"]["sound_effects"]] == [
        "assets/sfx/scene-01.mp3",
        "assets/sfx/scene-01.mp3",
    ]
    assert data["audio"]["music"][1]["scene_id"] == "scene-02"
    assert data["audio"]["sound_effects"][1]["scene_id"] == "scene-02"


def test_write_manifest_from_plan_writes_loadable_manifest(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    plan = build_production_plan(video, planner="deterministic")
    manifest_path = video / "manifest.yaml"

    write_manifest_from_plan(plan, manifest_path)

    manifest = load_manifest(manifest_path)
    assert manifest.slug == "episode-01"
    assert manifest.scenes[0].voiceover.output == "assets/voiceover/scene-01.mp3"
    assert manifest.scenes[0].visuals[0].type == "generated_motion"
    assert manifest.audio.music[0].path == "assets/music/scene-01.mp3"


def test_plan_json_round_trips_before_compiling(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    plan = build_production_plan(video, planner="deterministic")
    plan_path = video / "cache" / "planning" / "plan.json"

    write_plan_json(plan, plan_path)
    loaded = load_plan_json(plan_path)

    assert loaded.scenes[0].motion.output == "assets/motion/scene-01.mp4"


def test_compile_requires_visual_asset(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"
    _write_project(video)
    (video / "script.md").write_text(
        """## Scene 01: Cold Open

Voiceover:
Only narration.
""",
        encoding="utf-8",
    )
    plan = build_production_plan(video, planner="deterministic")

    with pytest.raises(ManifestCompileError, match="needs a visual"):
        manifest_dict_from_plan(plan)
