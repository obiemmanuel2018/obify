from pathlib import Path
import pytest
import yaml
from pydantic import ValidationError

from obify.core.manifest import load_manifest, ManifestModel


VALID_YAML = """
version: 1
title: "The Haunted Mansion"
slug: haunted-mansion

output:
  resolution: 1920x1080
  framerate: 30
  format: mp4
  codec: h264

scenes:
  - id: scene-01
    voiceover: assets/voiceover/scene-01.mp3
    visual:
      type: still
      path: assets/stills/scene-01.png
      ken_burns: slow_zoom_in
    transition_in: fade

  - id: scene-02
    voiceover: assets/voiceover/scene-02.mp3
    visual:
      type: motion
      path: assets/motion/scene-02.mp4
      fit: loop

audio:
  music:
    path: assets/music/bed.mp3
    volume_db: -22
    fade_in_sec: 2
    fade_out_sec: 3
  voiceover_gain_db: 0
"""


def test_load_valid_manifest(tmp_path: Path):
    p = tmp_path / "manifest.yaml"
    p.write_text(VALID_YAML)
    m = load_manifest(p)
    assert isinstance(m, ManifestModel)
    assert m.title == "The Haunted Mansion"
    assert m.slug == "haunted-mansion"
    assert len(m.scenes) == 2
    assert m.scenes[0].id == "scene-01"
    assert m.scenes[0].visual.type == "still"
    assert m.scenes[1].visual.type == "motion"
    assert m.audio.music.volume_db == -22
    assert m.output.resolution == "1920x1080"


def test_unknown_field_raises(tmp_path: Path):
    bad = VALID_YAML + "\nunknown_field: oops\n"
    p = tmp_path / "manifest.yaml"
    p.write_text(bad)
    with pytest.raises(ValidationError):
        load_manifest(p)


def test_scene_without_voiceover_raises(tmp_path: Path):
    data = yaml.safe_load(VALID_YAML)
    del data["scenes"][0]["voiceover"]
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data))
    with pytest.raises(ValidationError):
        load_manifest(p)


def test_unsupported_version_raises(tmp_path: Path):
    data = yaml.safe_load(VALID_YAML)
    data["version"] = 99
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data))
    with pytest.raises(ValidationError):
        load_manifest(p)


def test_invalid_resolution_raises(tmp_path: Path):
    data = yaml.safe_load(VALID_YAML)
    data["output"]["resolution"] = "not-a-resolution"
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data))
    with pytest.raises(ValidationError):
        load_manifest(p)


def test_intro_outro_optional(tmp_path: Path):
    data = yaml.safe_load(VALID_YAML)
    data["intro"] = {"visual": "assets/stills/intro.png", "duration_sec": 3, "voiceover": None}
    data["outro"] = {"visual": "assets/stills/outro.png", "duration_sec": 4, "voiceover": None}
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data))
    m = load_manifest(p)
    assert m.intro.duration_sec == 3
    assert m.outro.duration_sec == 4
