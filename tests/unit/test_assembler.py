from pathlib import Path
import yaml
import pytest

from obify.core.assembler import assemble, AssemblerError
from obify.core.models import StillVisual, MotionVisual, VideoVisual, VisualClip
from obify.core.settings import Settings
from obify.core.transcription import Word
from obify.generation.timing import VoiceoverAlignmentEntry, write_voiceover_alignment_cache


def _write_manifest(base: Path, body: dict) -> Path:
    p = base / "manifest.yaml"
    p.write_text(yaml.safe_dump(body))
    return p


def _make_video(tmp_path: Path) -> Path:
    base = tmp_path / "video"
    (base / "assets" / "voiceover").mkdir(parents=True)
    (base / "assets" / "stills").mkdir(parents=True)
    (base / "assets" / "motion").mkdir(parents=True)
    (base / "assets" / "video").mkdir(parents=True)
    (base / "assets" / "voiceover" / "scene-01.mp3").write_bytes(b"x")
    (base / "assets" / "voiceover" / "scene-02.mp3").write_bytes(b"x")
    (base / "assets" / "stills" / "scene-01.png").write_bytes(b"x")
    (base / "assets" / "stills" / "scene-01b.png").write_bytes(b"x")
    (base / "assets" / "motion" / "scene-02.mp4").write_bytes(b"x")
    (base / "assets" / "video" / "scene-02b.mp4").write_bytes(b"x")
    return base


def test_assemble_computes_cumulative_start_times(tmp_path: Path, monkeypatch):
    base = _make_video(tmp_path)
    _write_manifest(base, {
        "version": 1,
        "title": "Test", "slug": "test",
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {"id": "scene-01",
             "voiceover": "assets/voiceover/scene-01.mp3",
             "visual": {"type": "still", "path": "assets/stills/scene-01.png"}},
            {"id": "scene-02",
             "voiceover": "assets/voiceover/scene-02.mp3",
             "visuals": [
                 {"type": "motion", "path": "assets/motion/scene-02.mp4", "fit": "loop"},
                 {"type": "video", "path": "assets/video/scene-02b.mp4", "fit": "trim", "duration_sec": 1.0},
             ]},
        ],
    })
    durations = {
        "assets/voiceover/scene-01.mp3": 3.0,
        "assets/voiceover/scene-02.mp3": 4.0,
    }
    monkeypatch.setattr(
        "obify.core.assembler.probe_duration_sec",
        lambda p: durations[str(p.relative_to(base)).replace("\\", "/")],
    )

    sl = assemble(base / "manifest.yaml")
    assert sl.title == "Test"
    assert sl.slug == "test"
    assert len(sl.scenes) == 2
    assert sl.scenes[0].start_sec == 0.0
    assert sl.scenes[0].duration_sec == 3.0
    assert sl.scenes[1].start_sec == 3.0
    assert sl.scenes[1].duration_sec == 4.0
    assert isinstance(sl.scenes[0].visuals[0].visual, StillVisual)
    assert isinstance(sl.scenes[1].visuals[0].visual, MotionVisual)
    assert isinstance(sl.scenes[1].visuals[1].visual, VideoVisual)
    assert sl.scenes[1].visuals[1].visual.path == (base / "assets" / "video" / "scene-02b.mp4").resolve()
    assert sl.scenes[0].voiceover_path.is_absolute()


def test_assemble_resolves_generated_voiceover_and_motion_outputs(tmp_path: Path, monkeypatch):
    base = tmp_path / "video"
    (base / "assets" / "voiceover").mkdir(parents=True)
    (base / "assets" / "stills").mkdir(parents=True)
    (base / "assets" / "motion").mkdir(parents=True)
    (base / "assets" / "voiceover" / "scene-01.mp3").write_bytes(b"x")
    (base / "assets" / "stills" / "scene-01.png").write_bytes(b"x")
    (base / "assets" / "motion" / "scene-01.mp4").write_bytes(b"x")
    _write_manifest(base, {
        "version": 1,
        "title": "Generated",
        "slug": "generated",
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {
                "id": "scene-01",
                "voiceover": {
                    "type": "generated",
                    "output": "assets/voiceover/scene-01.mp3",
                    "generation": {"text": "Hello."},
                },
                "visual": {
                    "type": "generated_motion",
                    "source": "assets/stills/scene-01.png",
                    "output": "assets/motion/scene-01.mp4",
                    "generation": {"preset": "slow_product_push"},
                },
            },
        ],
    })
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 3.0)

    sl = assemble(base / "manifest.yaml")

    assert sl.scenes[0].voiceover_path == (base / "assets" / "voiceover" / "scene-01.mp3").resolve()
    visual = sl.scenes[0].visuals[0].visual
    assert isinstance(visual, MotionVisual)
    assert visual.path == (base / "assets" / "motion" / "scene-01.mp4").resolve()


def test_assemble_resolves_generated_video_output(tmp_path: Path, monkeypatch):
    base = tmp_path / "video"
    (base / "assets" / "voiceover").mkdir(parents=True)
    (base / "assets" / "video").mkdir(parents=True)
    (base / "assets" / "voiceover" / "scene-01.mp3").write_bytes(b"x")
    (base / "assets" / "video" / "scene-01.mp4").write_bytes(b"x")
    _write_manifest(base, {
        "version": 1,
        "title": "Generated",
        "slug": "generated",
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {
                "id": "scene-01",
                "voiceover": "assets/voiceover/scene-01.mp3",
                "visual": {
                    "type": "generated_video",
                    "output": "assets/video/scene-01.mp4",
                    "generation": {"prompt": "Cinematic dawn market street."},
                },
            },
        ],
    })
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 3.0)

    sl = assemble(base / "manifest.yaml")

    visual = sl.scenes[0].visuals[0].visual
    assert isinstance(visual, VideoVisual)
    assert visual.path == (base / "assets" / "video" / "scene-01.mp4").resolve()


def test_assemble_prefers_depthflow_motion_for_generated_still_when_available(tmp_path: Path, monkeypatch):
    base = tmp_path / "video"
    (base / "assets" / "voiceover").mkdir(parents=True)
    (base / "assets" / "stills").mkdir(parents=True)
    (base / "assets" / "motion").mkdir(parents=True)
    (base / "assets" / "voiceover" / "scene-01.mp3").write_bytes(b"x")
    (base / "assets" / "stills" / "scene-01.png").write_bytes(b"x")
    (base / "assets" / "motion" / "scene-01-main.mp4").write_bytes(b"x")
    _write_manifest(base, {
        "version": 1,
        "title": "Generated",
        "slug": "generated",
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "generation": {
            "defaults": {
                "motion": {"provider": "depthflow", "model": "cinematic-parallax"},
            }
        },
        "scenes": [
            {
                "id": "scene-01",
                "voiceover": "assets/voiceover/scene-01.mp3",
                "visual": {
                    "id": "scene-01-main",
                    "type": "generated_still",
                    "output": "assets/stills/scene-01.png",
                    "ken_burns": "slow_zoom_in",
                    "generation": {"prompt": "A cinematic still."},
                },
            },
        ],
    })
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 3.0)

    sl = assemble(base / "manifest.yaml")

    visual = sl.scenes[0].visuals[0].visual
    assert isinstance(visual, MotionVisual)
    assert visual.path == (base / "assets" / "motion" / "scene-01-main.mp4").resolve()


def test_assemble_channel_video_allows_shared_brand_asset(tmp_path: Path, monkeypatch):
    channel = tmp_path / "channels" / "the-footnoted"
    base = channel / "videos" / "episode-02"
    (base / "assets" / "voiceover").mkdir(parents=True)
    (channel / "brand").mkdir(parents=True)
    (base / "assets" / "voiceover" / "scene-01.mp3").write_bytes(b"x")
    (channel / "brand" / "ident-card.png").write_bytes(b"x")
    _write_manifest(base, {
        "version": 1,
        "title": "Test", "slug": "test",
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {"id": "scene-01",
             "voiceover": "assets/voiceover/scene-01.mp3",
             "visual": {"type": "still", "path": "../../brand/ident-card.png"}},
        ],
    })
    monkeypatch.setattr(
        "obify.core.assembler.probe_duration_sec",
        lambda p: 5.0,
    )

    sl = assemble(base / "manifest.yaml")

    assert sl.scenes[0].visuals[0].visual.path == (
        channel / "brand" / "ident-card.png"
    ).resolve()


def test_assemble_includes_intro_outro_in_total(tmp_path: Path, monkeypatch):
    base = _make_video(tmp_path)
    (base / "assets" / "stills" / "intro.png").write_bytes(b"x")
    (base / "assets" / "stills" / "outro.png").write_bytes(b"x")
    _write_manifest(base, {
        "version": 1,
        "title": "T", "slug": "t",
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {"id": "s1",
             "voiceover": "assets/voiceover/scene-01.mp3",
             "visual": {"type": "still", "path": "assets/stills/scene-01.png"}},
        ],
        "intro": {"visual": "assets/stills/intro.png", "duration_sec": 2, "voiceover": None},
        "outro": {"visual": "assets/stills/outro.png", "duration_sec": 3, "voiceover": None},
    })
    monkeypatch.setattr(
        "obify.core.assembler.probe_duration_sec",
        lambda p: 5.0,
    )

    sl = assemble(base / "manifest.yaml")
    assert sl.intro.duration_sec == 2.0
    assert sl.outro.duration_sec == 3.0
    assert sl.total_duration_sec == 10.0  # 2 + 5 + 3


def test_assemble_preserves_music_duration(tmp_path: Path, monkeypatch):
    base = _make_video(tmp_path)
    (base / "assets" / "music").mkdir(parents=True)
    (base / "assets" / "music" / "cue.mp3").write_bytes(b"x")
    _write_manifest(base, {
        "version": 1,
        "title": "T", "slug": "t",
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {"id": "s1",
             "voiceover": "assets/voiceover/scene-01.mp3",
             "visual": {"type": "still", "path": "assets/stills/scene-01.png"}},
        ],
        "audio": {
            "music": {
                "path": "assets/music/cue.mp3",
                "start_sec": 5,
                "duration_sec": 12.5,
                "volume_db": -12,
            },
        },
    })
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 20.0)

    sl = assemble(base / "manifest.yaml")
    assert sl.audio.music[0].duration_sec == pytest.approx(12.5)


def test_assemble_preserves_music_start_and_duration(tmp_path: Path, monkeypatch):
    base = _make_video(tmp_path)
    (base / "assets" / "music").mkdir(parents=True)
    (base / "assets" / "music" / "cue.mp3").write_bytes(b"x")
    _write_manifest(base, {
        "version": 1,
        "title": "T", "slug": "t",
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {"id": "s1",
             "voiceover": "assets/voiceover/scene-01.mp3",
             "visual": {"type": "still", "path": "assets/stills/scene-01.png"}},
        ],
        "audio": {
            "music": {
                "path": "assets/music/cue.mp3",
                "start_sec": 18,
                "duration_sec": 12,
                "volume_db": -8,
            },
        },
    })
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 30.0)

    sl = assemble(base / "manifest.yaml")
    assert sl.audio.music[0].start_sec == pytest.approx(18.0)
    assert sl.audio.music[0].duration_sec == pytest.approx(12.0)


def test_assemble_preserves_sound_effect_start_duration_and_loop(tmp_path: Path, monkeypatch):
    base = _make_video(tmp_path)
    (base / "assets" / "sfx").mkdir(parents=True)
    (base / "assets" / "sfx" / "impact.mp3").write_bytes(b"x")
    _write_manifest(base, {
        "version": 1,
        "title": "T", "slug": "t",
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {"id": "scene-01",
             "voiceover": "assets/voiceover/scene-01.mp3",
             "visual": {"type": "still", "path": "assets/stills/scene-01.png"}},
        ],
        "audio": {
            "sound_effects": {
                "path": "assets/sfx/impact.mp3",
                "start_sec": 2.5,
                "duration_sec": 1.5,
                "volume_db": -9,
                "loop": True,
            },
        },
    })
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 8.0)

    sl = assemble(base / "manifest.yaml")

    effect = sl.audio.sound_effects[0]
    assert effect.path == (base / "assets" / "sfx" / "impact.mp3").resolve()
    assert effect.start_sec == pytest.approx(2.5)
    assert effect.duration_sec == pytest.approx(1.5)
    assert effect.volume_db == pytest.approx(-9)
    assert effect.loop is True


def test_assemble_realigns_scene_anchored_music_to_measured_voiceover(tmp_path: Path, monkeypatch):
    base = _make_video(tmp_path)
    (base / "assets" / "music").mkdir(parents=True)
    (base / "assets" / "music" / "scene-02.mp3").write_bytes(b"x")
    _write_manifest(base, {
        "version": 1,
        "title": "T", "slug": "t",
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {"id": "scene-01",
             "voiceover": "assets/voiceover/scene-01.mp3",
             "visual": {"type": "still", "path": "assets/stills/scene-01.png"}},
            {"id": "scene-02",
             "voiceover": "assets/voiceover/scene-02.mp3",
             "visual": {"type": "motion", "path": "assets/motion/scene-02.mp4", "fit": "loop"}},
        ],
        "audio": {
            "music": {
                "path": "assets/music/scene-02.mp3",
                "start_scene_id": "scene-02",
                "role": "timed",
                "volume_db": -12,
            },
        },
    })
    durations = {
        "assets/voiceover/scene-01.mp3": 3.0,
        "assets/voiceover/scene-02.mp3": 4.0,
    }
    monkeypatch.setattr(
        "obify.core.assembler.probe_duration_sec",
        lambda p: durations[str(p.relative_to(base)).replace("\\", "/")],
    )

    sl = assemble(base / "manifest.yaml")

    cue = sl.audio.music[0]
    assert cue.start_scene_id == "scene-02"
    assert cue.end_scene_id == "scene-02"
    assert cue.timing_source == "measured_voiceover"
    assert cue.start_sec == pytest.approx(3.0)
    assert cue.duration_sec == pytest.approx(4.0)


def test_assemble_resolves_music_scene_range_to_measured_voiceover(tmp_path: Path, monkeypatch):
    base = _make_video(tmp_path)
    (base / "assets" / "music").mkdir(parents=True)
    (base / "assets" / "music" / "arc.mp3").write_bytes(b"x")
    _write_manifest(base, {
        "version": 1,
        "title": "T", "slug": "t",
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {"id": "scene-01",
             "voiceover": "assets/voiceover/scene-01.mp3",
             "visual": {"type": "still", "path": "assets/stills/scene-01.png"}},
            {"id": "scene-02",
             "voiceover": "assets/voiceover/scene-02.mp3",
             "visual": {"type": "motion", "path": "assets/motion/scene-02.mp4", "fit": "loop"}},
        ],
        "audio": {
            "music": {
                "path": "assets/music/arc.mp3",
                "role": "bed",
                "start_scene_id": "scene-02",
                "volume_db": -12,
            },
        },
    })
    durations = {
        "assets/voiceover/scene-01.mp3": 3.0,
        "assets/voiceover/scene-02.mp3": 4.0,
    }
    monkeypatch.setattr(
        "obify.core.assembler.probe_duration_sec",
        lambda p: durations[str(p.relative_to(base)).replace("\\", "/")],
    )

    sl = assemble(base / "manifest.yaml")

    cue = sl.audio.music[0]
    assert cue.start_scene_id == "scene-02"
    assert cue.end_scene_id == "scene-02"
    assert cue.timing_source == "measured_voiceover"
    assert cue.start_sec == pytest.approx(3.0)
    assert cue.duration_sec == pytest.approx(4.0)
    assert cue.loop is True


def test_assemble_realigns_scene_anchored_sfx_to_measured_voiceover(tmp_path: Path, monkeypatch):
    base = _make_video(tmp_path)
    (base / "assets" / "sfx").mkdir(parents=True)
    (base / "assets" / "sfx" / "scene-02.mp3").write_bytes(b"x")
    _write_manifest(base, {
        "version": 1,
        "title": "T", "slug": "t",
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {"id": "scene-01",
             "voiceover": "assets/voiceover/scene-01.mp3",
             "visual": {"type": "still", "path": "assets/stills/scene-01.png"}},
            {"id": "scene-02",
             "voiceover": "assets/voiceover/scene-02.mp3",
             "visual": {"type": "motion", "path": "assets/motion/scene-02.mp4", "fit": "loop"}},
        ],
        "audio": {
            "sound_effects": {
                "path": "assets/sfx/scene-02.mp3",
                "start_clip_id": "scene-02-clip-01",
                "volume_db": -9,
            },
        },
    })
    durations = {
        "assets/voiceover/scene-01.mp3": 3.0,
        "assets/voiceover/scene-02.mp3": 4.0,
    }
    monkeypatch.setattr(
        "obify.core.assembler.probe_duration_sec",
        lambda p: durations[str(p.relative_to(base)).replace("\\", "/")],
    )

    sl = assemble(base / "manifest.yaml")

    cue = sl.audio.sound_effects[0]
    assert cue.start_clip_id == "scene-02-clip-01"
    assert cue.end_clip_id == "scene-02-clip-01"
    assert cue.timing_source == "measured_visual_clip"
    assert cue.start_sec == pytest.approx(3.0)
    assert cue.duration_sec == pytest.approx(4.0)


def test_assemble_resolves_scene_anchored_ambience_with_lead_and_tail(tmp_path: Path, monkeypatch):
    base = _make_video(tmp_path)
    (base / "assets" / "sfx").mkdir(parents=True)
    (base / "assets" / "sfx" / "dry-wind.mp3").write_bytes(b"x")
    _write_manifest(base, {
        "version": 1,
        "title": "T", "slug": "t",
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {"id": "scene-01",
             "voiceover": "assets/voiceover/scene-01.mp3",
             "visual": {"type": "still", "path": "assets/stills/scene-01.png"}},
            {"id": "scene-02",
             "voiceover": "assets/voiceover/scene-02.mp3",
             "visual": {"type": "motion", "path": "assets/motion/scene-02.mp4", "fit": "loop"}},
        ],
        "audio": {
            "ambience": {
                "path": "assets/sfx/dry-wind.mp3",
                "start_scene_id": "scene-02",
                "end_scene_id": "scene-02",
                "starts_before_scene_sec": 0.75,
                "ends_after_scene_sec": 0.25,
                "volume_db": -18,
            },
        },
    })
    durations = {
        "assets/voiceover/scene-01.mp3": 3.0,
        "assets/voiceover/scene-02.mp3": 4.0,
    }
    monkeypatch.setattr(
        "obify.core.assembler.probe_duration_sec",
        lambda p: durations[str(p.relative_to(base)).replace("\\", "/")],
    )

    sl = assemble(base / "manifest.yaml")

    cue = sl.audio.ambience[0]
    assert cue.path == (base / "assets" / "sfx" / "dry-wind.mp3").resolve()
    assert cue.start_scene_id == "scene-02"
    assert cue.end_scene_id == "scene-02"
    assert cue.timing_source == "measured_voiceover"
    assert cue.start_sec == pytest.approx(2.25)
    assert cue.duration_sec == pytest.approx(4.75)
    assert cue.starts_before_scene_sec == pytest.approx(0.75)
    assert cue.ends_after_scene_sec == pytest.approx(0.25)
    assert cue.loop is True


def test_assemble_rejects_removed_music_alignment_fields(tmp_path: Path, monkeypatch):
    base = _make_video(tmp_path)
    (base / "assets" / "music").mkdir(parents=True)
    (base / "assets" / "music" / "cue.mp3").write_bytes(b"x")
    _write_manifest(base, {
        "version": 1,
        "title": "T", "slug": "t",
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {"id": "s1",
             "voiceover": "assets/voiceover/scene-01.mp3",
             "visual": {"type": "still", "path": "assets/stills/scene-01.png"}},
        ],
        "audio": {
            "music": {
                "path": "assets/music/cue.mp3",
                "align": "end",
                "duration_sec": 10,
                "volume_db": -8,
            },
        },
    })
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 30.0)

    with pytest.raises(Exception):
        assemble(base / "manifest.yaml")


def test_assemble_preserves_music_loop_options(tmp_path: Path, monkeypatch):
    base = _make_video(tmp_path)
    (base / "assets" / "music").mkdir(parents=True)
    (base / "assets" / "music" / "cue.mp3").write_bytes(b"x")
    _write_manifest(base, {
        "version": 1,
        "title": "T", "slug": "t",
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {"id": "s1",
             "voiceover": "assets/voiceover/scene-01.mp3",
             "visual": {"type": "still", "path": "assets/stills/scene-01.png"}},
        ],
        "audio": {
            "music": {
                "path": "assets/music/cue.mp3",
                "start_sec": 5,
                "duration_sec": 10,
                "loop": True,
                "volume_db": -8,
            },
        },
    })
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 20.0)

    sl = assemble(base / "manifest.yaml")
    assert sl.audio.music[0].loop is True


def test_assemble_preserves_voiceover_cleanup(tmp_path: Path, monkeypatch):
    base = _make_video(tmp_path)
    _write_manifest(base, {
        "version": 1,
        "title": "T", "slug": "t",
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {"id": "s1",
             "voiceover": "assets/voiceover/scene-01.mp3",
             "visual": {"type": "still", "path": "assets/stills/scene-01.png"}},
        ],
        "audio": {
            "voiceover_cleanup": {
                "enabled": True,
                "highpass_hz": 90,
                "noise_floor_db": -22,
            },
        },
    })
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 20.0)

    sl = assemble(base / "manifest.yaml")
    assert sl.audio.voiceover_cleanup.enabled is True
    assert sl.audio.voiceover_cleanup.highpass_hz == pytest.approx(90)
    assert sl.audio.voiceover_cleanup.noise_floor_db == pytest.approx(-22)


def test_assemble_applies_default_ken_burns_to_stills(tmp_path: Path, monkeypatch):
    base = _make_video(tmp_path)
    _write_manifest(base, {
        "version": 1,
        "title": "T", "slug": "t",
        "output": {
            "resolution": "1920x1080",
            "framerate": 30,
            "format": "mp4",
            "codec": "h264",
            "default_ken_burns": "subtle_zoom_in",
        },
        "scenes": [
            {"id": "s1",
             "voiceover": "assets/voiceover/scene-01.mp3",
             "visual": {"type": "still", "path": "assets/stills/scene-01.png"}},
        ],
    })
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 5.0)

    sl = assemble(base / "manifest.yaml")
    assert sl.output.default_ken_burns == "subtle_zoom_in"
    assert sl.scenes[0].visuals[0].visual.ken_burns == "subtle_zoom_in"


def test_assemble_preserves_render_quality(tmp_path: Path, monkeypatch):
    base = _make_video(tmp_path)
    _write_manifest(base, {
        "version": 1,
        "title": "T", "slug": "t",
        "output": {
            "resolution": "1920x1080",
            "framerate": 30,
            "format": "mp4",
            "codec": "h264",
            "render_quality": "master",
        },
        "scenes": [
            {"id": "s1",
             "voiceover": "assets/voiceover/scene-01.mp3",
             "visual": {"type": "still", "path": "assets/stills/scene-01.png"}},
        ],
    })
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 5.0)

    sl = assemble(base / "manifest.yaml")

    assert sl.output.render_quality == "master"


def test_explicit_ken_burns_wins_over_default(tmp_path: Path, monkeypatch):
    base = _make_video(tmp_path)
    _write_manifest(base, {
        "version": 1,
        "title": "T", "slug": "t",
        "output": {
            "resolution": "1920x1080",
            "framerate": 30,
            "format": "mp4",
            "codec": "h264",
            "default_ken_burns": "subtle_zoom_in",
        },
        "scenes": [
            {"id": "s1",
             "voiceover": "assets/voiceover/scene-01.mp3",
             "visual": {
                 "type": "still",
                 "path": "assets/stills/scene-01.png",
                 "ken_burns": "pan_right",
             }},
        ],
    })
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 5.0)

    sl = assemble(base / "manifest.yaml")
    assert sl.scenes[0].visuals[0].visual.ken_burns == "pan_right"


def test_assemble_text_overlays_and_title_card(tmp_path: Path, monkeypatch):
    base = _make_video(tmp_path)
    _write_manifest(base, {
        "version": 1,
        "title": "T", "slug": "t",
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {"id": "s1",
             "voiceover": "assets/voiceover/scene-01.mp3",
             "visual": {"type": "still", "path": "assets/stills/scene-01.png"},
             "title_card": "Opening Hook",
             "text_overlays": [
                 {
                     "text": "Manual caption",
                     "start_sec": 1,
                     "duration_sec": 2,
                     "kind": "caption",
                     "position": "lower",
                 }
             ]},
        ],
    })
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 5.0)

    sl = assemble(base / "manifest.yaml")
    overlays = sl.scenes[0].text_overlays
    assert [overlay.text for overlay in overlays] == ["Opening Hook", "Manual caption"]
    assert overlays[0].kind == "title"
    assert overlays[0].duration_sec == pytest.approx(3.0)


def test_assemble_preserves_visual_directorial_metadata(tmp_path: Path, monkeypatch):
    base = tmp_path / "video"
    (base / "assets" / "voiceover").mkdir(parents=True)
    (base / "assets" / "stills").mkdir(parents=True)
    (base / "assets" / "voiceover" / "s.mp3").write_bytes(b"x")
    (base / "assets" / "stills" / "s.png").write_bytes(b"x")
    _write_manifest(base, {
        "version": 1,
        "title": "T",
        "slug": "t",
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [{
            "id": "s1",
            "voiceover": "assets/voiceover/s.mp3",
            "visual": {
                "id": "s1_clip_01",
                "type": "still",
                "path": "assets/stills/s.png",
                "shot_type": "closeup",
                "edit": {"emphasis": "high", "hold_after_sec": 1.2},
                "camera": {"move": "locked", "intensity": "subtle", "anchor": "center"},
                "grade": {"temperature": "warm", "contrast": "soft", "saturation": "restrained"},
            },
        }],
    })
    monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 5.0)

    sl = assemble(base / "manifest.yaml", settings=Settings())
    clip = sl.scenes[0].visuals[0]

    assert clip.shot_type == "closeup"
    assert clip.edit.emphasis == "high"
    assert clip.edit.hold_after_sec == pytest.approx(1.2)
    assert clip.camera.move == "locked"
    assert clip.grade.temperature == "warm"


def test_assemble_missing_asset_raises(tmp_path: Path):
    base = tmp_path / "video"
    base.mkdir()
    _write_manifest(base, {
        "version": 1,
        "title": "T", "slug": "t",
        "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
        "scenes": [
            {"id": "s1",
             "voiceover": "assets/voiceover/missing.mp3",
             "visual": {"type": "still", "path": "assets/stills/x.png"}},
        ],
    })
    with pytest.raises(Exception):  # AssetResolutionError
        assemble(base / "manifest.yaml")


# ---------------------------------------------------------------------------
# Task 3: visual duration distribution tests
# ---------------------------------------------------------------------------

class TestVisualDurationDistribution:
    """Tests for _visual_clips() — distributing scene time across VisualClips."""

    def _make_scene_base(self, tmp_path: Path) -> Path:
        base = tmp_path / "video"
        (base / "assets" / "voiceover").mkdir(parents=True)
        (base / "assets" / "stills").mkdir(parents=True)
        (base / "assets" / "voiceover" / "s.mp3").write_bytes(b"x")
        (base / "assets" / "stills" / "a.png").write_bytes(b"x")
        (base / "assets" / "stills" / "b.png").write_bytes(b"x")
        (base / "assets" / "stills" / "c.png").write_bytes(b"x")
        return base

    def test_single_implicit_clip_fills_full_scene(self, tmp_path, monkeypatch):
        """A single clip with no duration_sec gets the whole scene duration."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "visual": {"type": "still", "path": "assets/stills/a.png"}}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 6.0)
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: _sentence_transcription(2.0, 6.0),
        )

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        assert len(clips) == 1
        assert clips[0].duration_sec == pytest.approx(6.0)

    def test_two_implicit_clips_infer_sentence_timing(self, tmp_path, monkeypatch):
        """Missing durations use internal sentence timing."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png"},
                            {"type": "still", "path": "assets/stills/b.png"},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 6.0)
        transcribe_called = []
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: transcribe_called.append(True) or _sentence_transcription(2.0, 6.0),
        )

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        assert len(clips) == 2
        assert transcribe_called == [True]
        assert clips[0].duration_sec == pytest.approx(2.0)
        assert clips[1].duration_sec == pytest.approx(4.0)

    def test_all_explicit_durations_preserved(self, tmp_path, monkeypatch):
        """When all clips have explicit durations they are preserved as-is."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png", "duration_sec": 2.0},
                            {"type": "still", "path": "assets/stills/b.png", "duration_sec": 4.0},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 6.0)
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: _sentence_transcription(2.0, 6.0),
        )

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        assert clips[0].duration_sec == pytest.approx(2.0)
        assert clips[1].duration_sec == pytest.approx(4.0)

    def test_mixed_explicit_and_implicit(self, tmp_path, monkeypatch):
        """One explicit + one implicit: implicit gets the remainder."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png", "duration_sec": 2.0},
                            {"type": "still", "path": "assets/stills/b.png"},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 6.0)
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: _sentence_transcription(2.0, 6.0),
        )

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        assert clips[0].duration_sec == pytest.approx(2.0)
        assert clips[1].duration_sec == pytest.approx(4.0)  # 6 - 2 = 4

    def test_exact_explicit_match_allowed(self, tmp_path, monkeypatch):
        """Explicit total exactly matching scene duration is fine (zero remainder)."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png", "duration_sec": 3.0},
                            {"type": "still", "path": "assets/stills/b.png", "duration_sec": 3.0},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 6.0)

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        assert clips[0].duration_sec == pytest.approx(3.0)
        assert clips[1].duration_sec == pytest.approx(3.0)

    def test_float_drift_within_tolerance_allowed(self, tmp_path, monkeypatch):
        """Float drift just under 1e-9 over scene duration is tolerated."""
        base = self._make_scene_base(tmp_path)
        # total explicit = 3.0000000001 (drift < 1e-9 margin)
        drift = 6.0 + 1e-10
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png", "duration_sec": drift},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 6.0)
        # Should not raise
        sl = assemble(base / "manifest.yaml")
        assert len(sl.scenes[0].visuals) == 1

    def test_explicit_overshoot_scales_proportionally(self, tmp_path, monkeypatch):
        """Explicit durations summing past scene duration are scaled down
        proportionally — relative rhythm preserved, sum matches exactly."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png", "duration_sec": 5.0},
                            {"type": "still", "path": "assets/stills/b.png", "duration_sec": 3.0},
                        ]}],
        })
        # voiceover is 6.0s; visuals sum to 8.0s — overshoot by 33%.
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 6.0)

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        # scale = 6 / 8 = 0.75 → durations 5*0.75=3.75, 3*0.75=2.25
        assert clips[0].duration_sec == pytest.approx(3.75)
        assert clips[1].duration_sec == pytest.approx(2.25)
        assert sum(c.duration_sec for c in clips) == pytest.approx(6.0)

    def test_explicit_undershoot_scales_proportionally(self, tmp_path, monkeypatch):
        """Explicit durations summing under scene duration are scaled up
        proportionally so the visuals cover the full voiceover."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png", "duration_sec": 2.0},
                            {"type": "still", "path": "assets/stills/b.png", "duration_sec": 1.0},
                        ]}],
        })
        # voiceover is 6.0s; visuals sum to 3.0s — undershoot by 50%.
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 6.0)

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        # scale = 6 / 3 = 2.0 → durations 2*2=4, 1*2=2
        assert clips[0].duration_sec == pytest.approx(4.0)
        assert clips[1].duration_sec == pytest.approx(2.0)
        assert sum(c.duration_sec for c in clips) == pytest.approx(6.0)

    def test_tiny_drift_scales_imperceptibly(self, tmp_path, monkeypatch):
        """A 3ms overshoot — the audit-vs-assembler bug from earlier —
        gets absorbed by proportional scaling, well under perception."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png", "duration_sec": 4.0},
                            {"type": "still", "path": "assets/stills/b.png", "duration_sec": 2.003},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 6.0)

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        assert sum(c.duration_sec for c in clips) == pytest.approx(6.0)
        # Both durations shifted by < 0.005s — imperceptible.
        assert clips[0].duration_sec == pytest.approx(4.0, abs=0.005)
        assert clips[1].duration_sec == pytest.approx(2.0, abs=0.005)

    def test_multi_implicit_clips_with_one_explicit(self, tmp_path, monkeypatch):
        """Two implicit clips share remaining time equally after one explicit clip."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png", "duration_sec": 2.0},
                            {"type": "still", "path": "assets/stills/b.png"},
                            {"type": "still", "path": "assets/stills/c.png"},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 8.0)
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: _sentence_transcription(2.0, 5.0, 8.0),
        )

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        assert clips[0].duration_sec == pytest.approx(2.0)
        assert clips[1].duration_sec == pytest.approx(3.0)  # (8 - 2) / 2 = 3
        assert clips[2].duration_sec == pytest.approx(3.0)


# ---------------------------------------------------------------------------
# Inferred-timing tests (sentence-boundary distribution in _visual_clips)
# ---------------------------------------------------------------------------


def _fake_transcription():
    """Return a Transcription with three words at known timestamps."""
    from obify.core.transcription import Transcription, Word
    return Transcription(words=[
        Word(start=0.0, end=0.5, text="Egypt"),
        Word(start=5.0, end=5.5, text="brick"),
        Word(start=20.0, end=20.5, text="Pharaoh"),
    ])


def _sentence_transcription(*end_times: float):
    """Build a Transcription where each given timestamp is the end of a
    sentence-terminating word (suffixed with '.')."""
    from obify.core.transcription import Transcription, Word
    words = [
        Word(start=max(0.0, t - 0.2), end=t, text=f"word{i}.")
        for i, t in enumerate(end_times)
    ]
    return Transcription(words=words)


def _timed_transcription(words: list[tuple[float, float, str]]):
    from obify.core.transcription import Transcription, Word
    return Transcription(words=[Word(start=s, end=e, text=t) for s, e, t in words])


class TestInferredTiming:
    """Tests for the inferred-timing branch in _visual_clips()."""

    def _make_scene_base(self, tmp_path: Path) -> Path:
        base = tmp_path / "video"
        (base / "assets" / "voiceover").mkdir(parents=True)
        (base / "assets" / "stills").mkdir(parents=True)
        (base / "assets" / "voiceover" / "s.mp3").write_bytes(b"x")
        for name in ("a.png", "b.png", "c.png"):
            (base / "assets" / "stills" / name).write_bytes(b"x")
        return base

    def test_scene_with_missing_durations_infers_sentence_timing(self, tmp_path, monkeypatch):
        """Missing durations trigger internal sentence timing."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png"},
                            {"type": "still", "path": "assets/stills/b.png"},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 6.0)
        transcribe_called = []
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: transcribe_called.append(True) or _fake_transcription(),
        )

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        assert transcribe_called == [True]
        assert clips[0].duration_sec == pytest.approx(3.0)
        assert clips[1].duration_sec == pytest.approx(3.0)

    def test_scene_with_explicit_durations_without_transcribing(self, tmp_path, monkeypatch):
        """Explicit visual durations do not transcribe."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png", "duration_sec": 2.0},
                            {"type": "still", "path": "assets/stills/b.png", "duration_sec": 4.0},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 6.0)
        transcribe_called = []
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: transcribe_called.append(True) or _fake_transcription(),
        )

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        assert transcribe_called == []
        assert clips[0].duration_sec == pytest.approx(2.0)
        assert clips[1].duration_sec == pytest.approx(4.0)

    def test_scene_with_missing_durations_uses_sentence_boundaries(self, tmp_path, monkeypatch):
        """Missing durations are distributed across Whisper sentence boundaries."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png"},
                            {"type": "still", "path": "assets/stills/b.png"},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 2.0)
        # Two sentence-end words at t=1.0 and t=2.0 → segments [0,1] and [1,2]
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: _sentence_transcription(1.0, 2.0),
        )

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        assert clips[0].duration_sec == pytest.approx(1.0)
        assert clips[1].duration_sec == pytest.approx(1.0)

    def test_per_clip_duration_sec_overrides_inferred_timing(self, tmp_path, monkeypatch):
        """An explicit duration_sec on a clip overrides the inferred value."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png"},
                            {"type": "still", "path": "assets/stills/b.png", "duration_sec": 99.0},
                        ]}],
        })
        # Scene duration must accommodate the explicit 99.0 in the override check;
        # but the override path bypasses the explicit-vs-scene check (it just
        # writes the value into the durations list).
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 200.0)
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: _sentence_transcription(50.0, 100.0),
        )

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        # Inferred would produce [50, 50]; explicit duration_sec forces clip 1 to 99.0.
        assert clips[1].duration_sec == pytest.approx(99.0)

    def test_scene_with_anchor_timing_prefers_clip_anchors(self, tmp_path, monkeypatch):
        """Multi-visual scenes use clip anchors before generic sentence splitting."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{
                "id": "s1",
                "voiceover": "assets/voiceover/s.mp3",
                "visuals": [
                    {
                        "type": "generated_still",
                        "output": "assets/stills/a.png",
                        "generation": {"prompt": "first"},
                        "anchor": "He waited for years",
                    },
                    {
                        "type": "generated_still",
                        "output": "assets/stills/b.png",
                        "generation": {"prompt": "second"},
                        "anchor": "everything changed",
                    },
                ],
            }],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 5.0)
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: _timed_transcription([
                (0.0, 0.5, "He"),
                (0.5, 1.0, "waited"),
                (1.0, 1.5, "for"),
                (1.5, 2.0, "years."),
                (2.0, 2.5, "Then,"),
                (2.5, 3.0, "everything"),
                (3.0, 4.0, "changed."),
            ]),
        )

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        assert clips[0].duration_sec == pytest.approx(2.5)
        assert clips[1].duration_sec == pytest.approx(2.5)

    def test_scene_with_alignment_cache_avoids_whisper_transcription(self, tmp_path, monkeypatch):
        """Provider timestamp cache is preferred over Whisper for visual timing."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{
                "id": "s1",
                "voiceover": "assets/voiceover/s.mp3",
                "visuals": [
                    {
                        "type": "generated_still",
                        "output": "assets/stills/a.png",
                        "generation": {"prompt": "first"},
                        "anchor": "He waited",
                    },
                    {
                        "type": "generated_still",
                        "output": "assets/stills/b.png",
                        "generation": {"prompt": "second"},
                        "anchor": "everything changed",
                    },
                ],
            }],
        })
        write_voiceover_alignment_cache(
            base,
            [
                VoiceoverAlignmentEntry(
                    scene_id="s1",
                    voiceover="assets/voiceover/s.mp3",
                    duration_sec=5.0,
                    words=(
                        Word(start=0.0, end=0.5, text="He"),
                        Word(start=0.5, end=2.0, text="waited."),
                        Word(start=2.0, end=2.5, text="Then"),
                        Word(start=2.5, end=3.0, text="everything"),
                        Word(start=3.0, end=5.0, text="changed."),
                    ),
                )
            ],
        )
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 5.0)
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: (_ for _ in ()).throw(AssertionError("Whisper should not run")),
        )

        sl = assemble(base / "manifest.yaml")

        clips = sl.scenes[0].visuals
        assert clips[0].duration_sec == pytest.approx(2.5)
        assert clips[1].duration_sec == pytest.approx(2.5)

    def test_scene_with_partial_anchor_data_falls_back_to_sentence_timing(self, tmp_path, monkeypatch):
        """If one clip cannot resolve an anchor, assembler falls back cleanly."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{
                "id": "s1",
                "voiceover": "assets/voiceover/s.mp3",
                "visuals": [
                    {
                        "type": "generated_still",
                        "output": "assets/stills/a.png",
                        "generation": {"prompt": "first"},
                        "anchor": "missing phrase",
                    },
                    {
                        "type": "generated_still",
                        "output": "assets/stills/b.png",
                        "generation": {"prompt": "second"},
                        "anchor": "second sentence",
                    },
                ],
            }],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 5.0)
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: _sentence_transcription(2.0, 5.0),
        )

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        assert clips[0].duration_sec == pytest.approx(2.0)
        assert clips[1].duration_sec == pytest.approx(3.0)
