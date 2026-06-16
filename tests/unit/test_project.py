from pathlib import Path

import yaml

from obify.core.project import (
    create_channel_layout,
    create_video_layout,
    load_project_config,
)


def test_create_channel_layout_creates_inputs_assets_and_videos(tmp_path: Path):
    channel = tmp_path / "channels" / "the-footnoted"

    create_channel_layout(channel)

    for subdir in (
        "inputs/brand",
        "inputs/references",
        "inputs/existing-assets",
        "assets/brand",
        "assets/stills",
        "assets/motion",
        "assets/video",
        "assets/music",
        "assets/sfx",
        "templates/adapters",
        "templates/vendor",
        "videos",
    ):
        assert (channel / subdir).is_dir()


def test_create_video_layout_creates_script_first_project_dirs(tmp_path: Path):
    video = tmp_path / "channels" / "the-footnoted" / "videos" / "episode-01"

    create_video_layout(video)

    for subdir in (
        "inputs/references",
        "inputs/brand",
        "inputs/existing-assets",
        "assets/voiceover",
        "assets/stills",
        "assets/motion",
        "assets/video",
        "assets/music",
        "assets/sfx",
        "assets/captions",
        "assets/thumbnails",
        "cache/planning",
        "cache/generation",
        "cache/render",
        "cache/qa",
        "templates",
        "output",
    ):
        assert (video / subdir).is_dir()


def test_load_project_config_merges_channel_and_video_config(tmp_path: Path):
    channel = tmp_path / "channels" / "the-footnoted"
    video = channel / "videos" / "episode-01"
    video.mkdir(parents=True)
    (channel / "channel.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "The Footnoted",
                "defaults": {
                    "output": {"resolution": "1920x1080", "style": "cinematic"},
                    "generation": {"defaults": {"motion": {"provider": "fal"}}},
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    (video / "obify.yaml").write_text(
        yaml.safe_dump(
            {
                "title": "Episode 01",
                "defaults": {
                    "output": {"style": "archival documentary"},
                    "generation": {"defaults": {"motion": {"model": "kling"}}},
                },
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    config = load_project_config(video)

    assert config.channel_dir == channel.resolve()
    assert config.effective_config["name"] == "The Footnoted"
    assert config.effective_config["title"] == "Episode 01"
    assert config.effective_config["defaults"]["output"]["resolution"] == "1920x1080"
    assert config.effective_config["defaults"]["output"]["style"] == "archival documentary"
    assert (
        config.effective_config["defaults"]["generation"]["defaults"]["motion"]["provider"]
        == "fal"
    )
    assert (
        config.effective_config["defaults"]["generation"]["defaults"]["motion"]["model"]
        == "kling"
    )
