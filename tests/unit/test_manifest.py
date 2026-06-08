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
    duration_sec: 12.5
  voiceover_gain_db: 0
"""

VALID_YAML_PLURAL = """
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
    visuals:
      - type: still
        path: assets/stills/scene-01.png
        ken_burns: slow_zoom_in
        duration_sec: 2.0
      - type: still
        path: assets/stills/scene-01b.png

  - id: scene-02
    voiceover: assets/voiceover/scene-02.mp3
    visuals:
      - type: motion
        path: assets/motion/scene-02.mp4
        fit: loop
      - type: video
        path: assets/video/interview.mp4
        fit: trim
        duration: 2.5
      - type: generated_video
        output: assets/video/generated.mp4
        generation:
          prompt: cinematic market street

audio:
  music:
    - path: assets/music/bed.mp3
      volume_db: -22
      duration_sec: 12.5
  voiceover_gain_db: 0
"""


# ---------------------------------------------------------------------------
# Backward-compatible singular form
# ---------------------------------------------------------------------------

def test_load_valid_manifest_singular_visual(tmp_path: Path):
    """Singular visual: is normalized to visuals: [...]."""
    p = tmp_path / "manifest.yaml"
    p.write_text(VALID_YAML)
    m = load_manifest(p)
    assert isinstance(m, ManifestModel)
    assert m.title == "The Haunted Mansion"
    assert m.slug == "haunted-mansion"
    assert len(m.scenes) == 2
    assert m.scenes[0].id == "scene-01"
    # After normalization: visuals is a list
    assert len(m.scenes[0].visuals) == 1
    assert m.scenes[0].visuals[0].type == "still"
    assert m.scenes[1].visuals[0].type == "motion"
    # duration_sec is None because the singular form carries no explicit duration
    assert m.scenes[0].visuals[0].duration_sec is None
    # Singular music form: normalized to a list
    assert isinstance(m.audio.music, list)
    assert len(m.audio.music) == 1
    assert m.audio.music[0].volume_db == -22
    assert m.output.resolution == "1920x1080"


def test_load_valid_manifest_plural_visual(tmp_path: Path):
    """Plural visuals: form is accepted and preserved."""
    p = tmp_path / "manifest.yaml"
    p.write_text(VALID_YAML_PLURAL)
    m = load_manifest(p)
    s0 = m.scenes[0]
    assert len(s0.visuals) == 2
    assert s0.visuals[0].type == "still"
    assert s0.visuals[0].duration_sec == 2.0
    assert s0.visuals[1].duration_sec is None
    # Plural music list form
    assert len(m.audio.music) == 1
    assert m.audio.music[0].volume_db == -22
    assert m.scenes[1].visuals[1].type == "video"
    assert m.scenes[1].visuals[1].fit == "trim"
    assert m.scenes[1].visuals[1].duration_sec == 2.5
    assert m.scenes[1].visuals[2].type == "generated_video"
    assert m.scenes[1].visuals[2].output == "assets/video/generated.mp4"


def test_motion_and_video_duration_aliases_load(tmp_path: Path):
    data = yaml.safe_load(VALID_YAML_PLURAL)
    data["scenes"][1]["visuals"] = [
        {"type": "motion", "path": "assets/motion/a.mp4", "duration": 3},
        {"type": "generated_motion", "source": "assets/stills/a.png", "output": "assets/motion/b.mp4", "duration": 4},
        {"type": "video", "path": "assets/video/a.mp4", "duration": 5},
        {"type": "generated_video", "output": "assets/video/b.mp4", "duration": 6},
    ]
    data["generation"] = {
        "defaults": {
            "motion": {"provider": "fal", "duration": 7},
            "video": {"provider": "fal", "duration": 8},
        }
    }
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data), encoding="utf-8")

    manifest = load_manifest(p)

    assert [visual.duration_sec for visual in manifest.scenes[1].visuals] == [3, 4, 5, 6]
    assert manifest.generation.defaults.motion.duration_sec == 7
    assert manifest.generation.defaults.video.duration_sec == 8


def test_music_start_sec_defaults_to_zero(tmp_path: Path):
    p = tmp_path / "manifest.yaml"
    p.write_text(VALID_YAML)
    m = load_manifest(p)
    assert m.audio.music[0].start_sec == 0.0


def test_music_start_sec_explicit(tmp_path: Path):
    data = yaml.safe_load(VALID_YAML)
    data["audio"]["music"]["start_sec"] = 5.5
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data))
    m = load_manifest(p)
    assert m.audio.music[0].start_sec == 5.5


def test_music_duration_sec_explicit(tmp_path: Path):
    data = yaml.safe_load(VALID_YAML)
    data["audio"]["music"]["duration_sec"] = 12.5
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data))
    m = load_manifest(p)
    assert m.audio.music[0].duration_sec == 12.5


def test_role_based_bed_and_timed_duration_can_be_omitted(tmp_path: Path):
    data = yaml.safe_load(VALID_YAML_PLURAL)
    data["scenes"] = [{
        "id": "scene-01",
        "voiceover": "assets/voiceover/scene-01.mp3",
        "visuals": [
            {"type": "still", "path": "assets/stills/a.png", "duration_sec": 2.0},
            {"type": "still", "path": "assets/stills/b.png", "duration_sec": 2.0},
            {"type": "still", "path": "assets/stills/c.png", "duration_sec": 1.0},
        ],
    }]
    data["audio"]["music"] = [
        {
            "path": "assets/music/intro.mp3",
            "role": "timed",
            "volume_db": -12,
            "start_sec": 0.0,
            "duration_sec": 1.0,
        },
        {
            "path": "assets/music/bed.mp3",
            "role": "bed",
        },
        {
            "path": "assets/music/timed.mp3",
            "role": "timed",
            "volume_db": -12,
            "start_sec": 2.0,
        },
    ]
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data))

    m = load_manifest(p)

    assert [
        (cue.path, cue.role, cue.start_sec, cue.duration_sec, cue.loop)
        for cue in m.audio.music
    ] == [
        ("assets/music/intro.mp3", "timed", 0.0, 1.0, True),
        ("assets/music/bed.mp3", "bed", 1.0, 1.0, True),
        ("assets/music/timed.mp3", "timed", 2.0, 2.0, True),
    ]


def test_omitted_bed_start_defaults_to_zero_when_bed_is_first(tmp_path: Path):
    data = yaml.safe_load(VALID_YAML_PLURAL)
    data["scenes"] = [{
        "id": "scene-01",
        "voiceover": "assets/voiceover/scene-01.mp3",
        "visuals": [
            {"type": "still", "path": "assets/stills/a.png", "duration_sec": 2.0},
            {"type": "still", "path": "assets/stills/b.png", "duration_sec": 2.0},
            {"type": "still", "path": "assets/stills/c.png", "duration_sec": 1.0},
        ],
    }]
    data["audio"]["music"] = [
        {
            "path": "assets/music/bed.mp3",
            "role": "bed",
        },
        {
            "path": "assets/music/timed.mp3",
            "role": "timed",
            "volume_db": -12,
            "start_sec": 2.0,
            "duration_sec": 1.0,
        },
    ]
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data))

    m = load_manifest(p)

    assert [
        (cue.path, cue.role, cue.start_sec, cue.duration_sec)
        for cue in m.audio.music
    ] == [
        ("assets/music/bed.mp3", "bed", 0.0, 2.0),
        ("assets/music/timed.mp3", "timed", 2.0, 1.0),
        ("assets/music/bed.mp3", "bed", 3.0, 1.0),
    ]


def test_bed_loop_false_is_preserved(tmp_path: Path):
    data = yaml.safe_load(VALID_YAML_PLURAL)
    data["scenes"] = [{
        "id": "scene-01",
        "voiceover": "assets/voiceover/scene-01.mp3",
        "visuals": [
            {"type": "still", "path": "assets/stills/a.png", "duration_sec": 2.0},
        ],
    }]
    data["audio"]["music"] = [{
        "path": "assets/music/bed.mp3",
        "role": "bed",
        "volume_db": -16,
        "loop": False,
    }]
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data))

    m = load_manifest(p)

    assert len(m.audio.music) == 1
    assert m.audio.music[0].role == "bed"
    assert m.audio.music[0].loop is False


def test_bed_volume_defaults_to_minus_16(tmp_path: Path):
    data = yaml.safe_load(VALID_YAML_PLURAL)
    data["scenes"] = [{
        "id": "scene-01",
        "voiceover": "assets/voiceover/scene-01.mp3",
        "visuals": [
            {"type": "still", "path": "assets/stills/a.png", "duration_sec": 2.0},
        ],
    }]
    data["audio"]["music"] = [{
        "path": "assets/music/bed.mp3",
        "role": "bed",
    }]
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data))

    m = load_manifest(p)

    assert m.audio.music[0].volume_db == -16.0


def test_still_fit_defaults_to_cover(tmp_path: Path):
    p = tmp_path / "manifest.yaml"
    p.write_text(VALID_YAML)
    m = load_manifest(p)
    assert m.scenes[0].visuals[0].fit == "cover"


def test_still_fit_can_be_contain(tmp_path: Path):
    data = yaml.safe_load(VALID_YAML)
    data["scenes"][0]["visual"]["fit"] = "contain"
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data))
    m = load_manifest(p)
    assert m.scenes[0].visuals[0].fit == "contain"


def test_music_list_form_explicit(tmp_path: Path):
    data = yaml.safe_load(VALID_YAML)
    data["audio"]["music"] = [
        {"path": "assets/music/a.mp3", "volume_db": -12,
         "duration_sec": 5.0, "start_sec": 10.0},
        {"path": "assets/music/b.mp3", "volume_db": -18,
         "duration_sec": 4.0},
    ]
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data))
    m = load_manifest(p)
    assert len(m.audio.music) == 2
    assert m.audio.music[0].start_sec == 10.0
    assert m.audio.music[1].start_sec == 0.0


def test_music_none_normalizes_to_empty_list(tmp_path: Path):
    data = yaml.safe_load(VALID_YAML)
    del data["audio"]["music"]
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data))
    m = load_manifest(p)
    assert m.audio.music == []


def test_both_visual_and_visuals_raises(tmp_path: Path):
    data = yaml.safe_load(VALID_YAML)
    data["scenes"][0]["visuals"] = [data["scenes"][0]["visual"]]
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data))
    with pytest.raises(ValidationError):
        load_manifest(p)


def test_neither_visual_nor_visuals_raises(tmp_path: Path):
    data = yaml.safe_load(VALID_YAML)
    del data["scenes"][0]["visual"]
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data))
    with pytest.raises(ValidationError):
        load_manifest(p)


# ---------------------------------------------------------------------------
# Unchanged validation rules
# ---------------------------------------------------------------------------

def test_unknown_field_raises(tmp_path: Path):
    bad = VALID_YAML + "\nunknown_field: oops\n"
    p = tmp_path / "manifest.yaml"
    p.write_text(bad)
    with pytest.raises(ValidationError):
        load_manifest(p)


def test_scene_without_voiceover_is_allowed(tmp_path: Path):
    data = yaml.safe_load(VALID_YAML)
    del data["scenes"][0]["voiceover"]
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data))
    manifest = load_manifest(p)
    assert manifest.scenes[0].voiceover is None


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


# ---------------------------------------------------------------------------
# Removed field rejection
# ---------------------------------------------------------------------------

def test_manifest_rejects_visual_description_field(tmp_path: Path):
    """`description` was a free-text note about each visual used for the old
    anchor-checking audit. It was removed — the manifest should now reject
    extra fields on visual clips so stale producer files surface clearly."""
    manifest_text = """
version: 1
title: T
slug: t
output:
  resolution: 1920x1080
  framerate: 30
  format: mp4
  codec: h264
scenes:
  - id: s1
    voiceover: vo.mp3
    visuals:
      - type: still
        path: img.png
        description: "A map of ancient Egypt"
"""
    p = tmp_path / "manifest.yaml"
    p.write_text(manifest_text)
    with pytest.raises(ValidationError, match="(?i)description"):
        load_manifest(p)


def test_manifest_rejects_removed_pace_field(tmp_path: Path):
    manifest_text = """
version: 1
title: T
slug: t
output:
  resolution: 1920x1080
  framerate: 30
  format: mp4
  codec: h264
scenes:
  - id: s1
    voiceover: vo.mp3
    pace: agent
    visuals:
      - type: still
        path: img.png
"""
    p = tmp_path / "manifest.yaml"
    p.write_text(manifest_text)
    with pytest.raises((ValueError, ValidationError), match="pace.*removed"):
        load_manifest(p)


def test_manifest_rejects_removed_pace_field_even_with_duration_sec(tmp_path: Path):
    manifest_text = """
version: 1
title: T
slug: t
output:
  resolution: 1920x1080
  framerate: 30
  format: mp4
  codec: h264
scenes:
  - id: s1
    voiceover: vo.mp3
    pace: agent
    visuals:
      - type: still
        path: img.png
        duration_sec: 5.0
"""
    p = tmp_path / "manifest.yaml"
    p.write_text(manifest_text)
    with pytest.raises((ValueError, ValidationError), match="pace.*removed"):
        load_manifest(p)


def test_manifest_rejects_removed_manual_pace_field(tmp_path: Path):
    manifest_text = """
version: 1
title: T
slug: t
output:
  resolution: 1920x1080
  framerate: 30
  format: mp4
  codec: h264
scenes:
  - id: s1
    voiceover: vo.mp3
    pace: manual
    visuals:
      - type: still
        path: img.png
"""
    p = tmp_path / "manifest.yaml"
    (tmp_path / "vo.mp3").write_bytes(b"x")
    (tmp_path / "img.png").write_bytes(b"x")
    p.write_text(manifest_text)
    with pytest.raises((ValueError, ValidationError), match="pace.*removed"):
        load_manifest(p)


def test_manifest_rejects_removed_manual_pace_field_even_with_duration_sec(tmp_path: Path):
    manifest_text = """
version: 1
title: T
slug: t
output:
  resolution: 1920x1080
  framerate: 30
  format: mp4
  codec: h264
scenes:
  - id: s1
    voiceover: vo.mp3
    pace: manual
    visuals:
      - type: still
        path: img.png
        duration_sec: 5
"""
    p = tmp_path / "manifest.yaml"
    (tmp_path / "vo.mp3").write_bytes(b"x")
    (tmp_path / "img.png").write_bytes(b"x")
    p.write_text(manifest_text)
    with pytest.raises((ValueError, ValidationError), match="pace.*removed"):
        load_manifest(p)


def test_output_spec_transition_dur_sec_default():
    from obify.core.manifest import OutputSpec
    spec = OutputSpec(resolution="1920x1080", framerate=30, format="mp4", codec="h264")
    assert spec.transition_dur_sec == 0.3


def test_output_spec_transition_dur_sec_explicit():
    from obify.core.manifest import OutputSpec
    spec = OutputSpec(
        resolution="1920x1080", framerate=30, format="mp4", codec="h264",
        transition_dur_sec=0.5,
    )
    assert spec.transition_dur_sec == 0.5


def test_output_spec_style_default_and_explicit():
    from obify.core.manifest import OutputSpec
    default = OutputSpec(resolution="1920x1080", framerate=30, format="mp4", codec="h264")
    assert default.style == "standard"
    explicit = OutputSpec(
        resolution="1920x1080", framerate=30, format="mp4", codec="h264",
        style="cinematic",
    )
    assert explicit.style == "cinematic"


def test_output_spec_default_ken_burns_explicit():
    from obify.core.manifest import OutputSpec
    spec = OutputSpec(
        resolution="1920x1080", framerate=30, format="mp4", codec="h264",
        default_ken_burns="subtle_zoom_in",
    )
    assert spec.default_ken_burns == "subtle_zoom_in"


def test_output_spec_ken_burns_quality_default_and_explicit():
    from obify.core.manifest import OutputSpec
    default = OutputSpec(resolution="1920x1080", framerate=30, format="mp4", codec="h264")
    explicit = OutputSpec(
        resolution="1920x1080", framerate=30, format="mp4", codec="h264",
        ken_burns_quality="premium",
    )
    assert default.ken_burns_quality == "standard"
    assert explicit.ken_burns_quality == "premium"


def test_manifest_accepts_richer_transition_names(tmp_path):
    data = yaml.safe_load(VALID_YAML)
    data["scenes"][1]["transition_in"] = "wipe_left"
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data))
    spec = load_manifest(p)
    assert spec.scenes[1].transition_in == "wipe_left"


def test_manifest_parses_title_card_and_text_overlays(tmp_path):
    data = yaml.safe_load(VALID_YAML)
    data["scenes"][0]["title_card"] = "Opening Hook"
    data["scenes"][0]["text_overlays"] = [
        {
            "text": "A lower caption",
            "start_sec": 1.0,
            "duration_sec": 2.0,
            "kind": "caption",
            "position": "lower",
        }
    ]
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data))
    spec = load_manifest(p)
    assert spec.scenes[0].title_card == "Opening Hook"
    assert spec.scenes[0].text_overlays[0].text == "A lower caption"


def test_manifest_rejects_empty_text_overlay(tmp_path):
    data = yaml.safe_load(VALID_YAML)
    data["scenes"][0]["text_overlays"] = [{"text": "   "}]
    p = tmp_path / "manifest.yaml"
    p.write_text(yaml.safe_dump(data))
    with pytest.raises(ValidationError, match="text overlay"):
        load_manifest(p)


def test_manifest_with_cue_produces_migration_error(tmp_path):
    """The cue mechanism was removed in favor of pace: agent."""
    manifest_text = """
version: 1
title: T
slug: t
output:
  resolution: 1920x1080
  framerate: 30
  format: mp4
  codec: h264
scenes:
  - id: s1
    voiceover: vo.mp3
    visuals:
      - type: still
        path: img.png
        cue: "Pharaoh tells them"
"""
    p = tmp_path / "manifest.yaml"
    p.write_text(manifest_text)
    with pytest.raises((ValueError, ValidationError),
                       match="cue.*removed.*duration_sec"):
        load_manifest(p)
