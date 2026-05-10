from pathlib import Path
import yaml
import pytest

from obify.core.assembler import assemble, AssemblerError
from obify.core.models import StillVisual, MotionVisual, VisualClip


def _write_manifest(base: Path, body: dict) -> Path:
    p = base / "manifest.yaml"
    p.write_text(yaml.safe_dump(body))
    return p


def _make_video(tmp_path: Path) -> Path:
    base = tmp_path / "video"
    (base / "assets" / "voiceover").mkdir(parents=True)
    (base / "assets" / "stills").mkdir(parents=True)
    (base / "assets" / "motion").mkdir(parents=True)
    (base / "assets" / "voiceover" / "scene-01.mp3").write_bytes(b"x")
    (base / "assets" / "voiceover" / "scene-02.mp3").write_bytes(b"x")
    (base / "assets" / "stills" / "scene-01.png").write_bytes(b"x")
    (base / "assets" / "stills" / "scene-01b.png").write_bytes(b"x")
    (base / "assets" / "motion" / "scene-02.mp4").write_bytes(b"x")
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
             "visual": {"type": "motion", "path": "assets/motion/scene-02.mp4", "fit": "loop"}},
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
    assert sl.scenes[0].voiceover_path.is_absolute()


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

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        assert len(clips) == 1
        assert clips[0].duration_sec == pytest.approx(6.0)

    def test_two_implicit_clips_default_to_sentence_pace(self, tmp_path, monkeypatch):
        """Multiple implicit clips with no pace use sentence pacing by default."""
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
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: _sentence_transcription(2.0, 6.0),
        )

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        assert len(clips) == 2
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

    def test_exceed_scene_duration_raises(self, tmp_path, monkeypatch):
        """Explicit durations summing past scene duration raise ValueError."""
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
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 6.0)

        with pytest.raises(ValueError, match="exceeds scene duration"):
            assemble(base / "manifest.yaml")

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

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        assert clips[0].duration_sec == pytest.approx(2.0)
        assert clips[1].duration_sec == pytest.approx(3.0)  # (8 - 2) / 2 = 3
        assert clips[2].duration_sec == pytest.approx(3.0)


# ---------------------------------------------------------------------------
# Task 6: pace dispatch tests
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


class TestPaceDispatch:
    """Tests for the pace dispatch branch in _visual_clips() (Task 6)."""

    def _make_scene_base(self, tmp_path: Path) -> Path:
        base = tmp_path / "video"
        (base / "assets" / "voiceover").mkdir(parents=True)
        (base / "assets" / "stills").mkdir(parents=True)
        (base / "assets" / "voiceover" / "s.mp3").write_bytes(b"x")
        for name in ("a.png", "b.png", "c.png"):
            (base / "assets" / "stills" / name).write_bytes(b"x")
        return base

    def test_scene_with_no_pace_defaults_to_sentences_for_implicit_clips(self, tmp_path, monkeypatch):
        """No pace on multiple implicit clips uses sentence pacing."""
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

    def test_scene_with_pace_sentences_calls_strategy(self, tmp_path, monkeypatch):
        """pace: sentences → durations come from sentences strategy."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "pace": "sentences",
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

    def test_scene_with_pace_agent_calls_strategy(self, tmp_path, monkeypatch):
        """pace: agent → strategy lookup is called and its durations are used."""
        from obify.core.pace import PaceResult

        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "pace": "agent",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png",
                             "description": "first clip description"},
                            {"type": "still", "path": "assets/stills/b.png",
                             "description": "second clip description"},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 10.0)
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: _fake_transcription(),
        )

        called_with = {}

        def fake_strategy(scene, transcription, scene_duration, settings):
            called_with["scene"] = scene
            called_with["transcription"] = transcription
            called_with["scene_duration"] = scene_duration
            called_with["settings"] = settings
            return PaceResult(durations=[3.0, 7.0])

        def fake_get(name):
            assert name == "agent"
            return fake_strategy

        monkeypatch.setattr("obify.core.assembler.get_pace_strategy", fake_get, raising=False)

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        assert "scene" in called_with, "strategy must be invoked"
        assert called_with["scene_duration"] == pytest.approx(10.0)
        assert clips[0].duration_sec == pytest.approx(3.0)
        assert clips[1].duration_sec == pytest.approx(7.0)

    def test_pace_agent_failure_falls_back_to_sentences(self, tmp_path, monkeypatch):
        """pace: agent failures should not block rendering when sentence fallback works."""
        from obify.core.pace import PaceResult

        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "pace": "agent",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png",
                             "description": "first beat description"},
                            {"type": "still", "path": "assets/stills/b.png",
                             "description": "second beat description"},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 10.0)
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: _sentence_transcription(4.0, 10.0),
        )

        def agent_strategy(scene, transcription, scene_duration, settings):
            raise RuntimeError("agent unavailable")

        def sentence_strategy(scene, transcription, scene_duration, settings):
            return PaceResult(durations=[4.0, 6.0])

        def fake_get(name):
            return agent_strategy if name == "agent" else sentence_strategy

        monkeypatch.setattr("obify.core.assembler.get_pace_strategy", fake_get, raising=False)

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        assert clips[0].duration_sec == pytest.approx(4.0)
        assert clips[1].duration_sec == pytest.approx(6.0)

    def test_pace_unknown_raises(self, tmp_path, monkeypatch):
        """An unregistered pace value raises AssemblerError naming the pace.

        Note: SceneSpec.pace is constrained by Pydantic to Literal["sentences", "agent"],
        so a manifest with `pace: bogus` would fail at the manifest layer. To reach the
        assembler dispatch branch with an unknown pace we monkey-patch
        get_pace_strategy in the assembler namespace to raise UnknownPaceError, which
        is the same path the assembler hits if a registry lookup fails.
        """
        from obify.core.pace import UnknownPaceError
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "scene-bogus", "voiceover": "assets/voiceover/s.mp3",
                        "pace": "sentences",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png"},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 6.0)
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: _fake_transcription(),
        )

        def raising_get(name):
            raise UnknownPaceError(f"Unknown pace strategy: bogus")

        monkeypatch.setattr("obify.core.assembler.get_pace_strategy", raising_get, raising=False)

        with pytest.raises(AssemblerError, match="bogus"):
            assemble(base / "manifest.yaml")

    def test_per_clip_duration_sec_overrides_pace_result(self, tmp_path, monkeypatch):
        """An explicit duration_sec on a clip overrides the strategy's value."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "pace": "sentences",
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
        # Strategy would have produced [50, 50]; override forces clip 1 to 99.0.
        assert clips[1].duration_sec == pytest.approx(99.0)

    def test_pace_agent_fills_missing_ken_burns(self, tmp_path, monkeypatch):
        """A still without explicit ken_burns gets the agent's suggestion."""
        from obify.core.pace import PaceResult

        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "pace": "agent",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png",
                             "description": "first beat"},
                            {"type": "still", "path": "assets/stills/b.png",
                             "description": "second beat"},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 10.0)
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: _fake_transcription(),
        )

        def fake_strategy(scene, transcription, scene_duration, settings):
            return PaceResult(
                durations=[5.0, 5.0],
                ken_burns=["dramatic_zoom_in", "subtle_zoom_out"],
            )

        monkeypatch.setattr(
            "obify.core.assembler.get_pace_strategy",
            lambda name: fake_strategy,
            raising=False,
        )

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        assert clips[0].visual.ken_burns == "dramatic_zoom_in"
        assert clips[1].visual.ken_burns == "subtle_zoom_out"

    def test_pace_explicit_ken_burns_wins_over_agent(self, tmp_path, monkeypatch):
        """Explicit ken_burns in YAML overrides the agent's suggestion."""
        from obify.core.pace import PaceResult

        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "pace": "agent",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png",
                             "ken_burns": "pan_left",
                             "description": "explicit override"},
                            {"type": "still", "path": "assets/stills/b.png",
                             "description": "agent picks"},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 10.0)
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: _fake_transcription(),
        )

        def fake_strategy(scene, transcription, scene_duration, settings):
            return PaceResult(
                durations=[5.0, 5.0],
                ken_burns=["dramatic_zoom_in", "subtle_zoom_out"],
            )

        monkeypatch.setattr(
            "obify.core.assembler.get_pace_strategy",
            lambda name: fake_strategy,
            raising=False,
        )

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        # Explicit YAML ken_burns wins on clip 0; agent's suggestion is dropped.
        assert clips[0].visual.ken_burns == "pan_left"
        # Agent's suggestion fills clip 1 (no explicit value).
        assert clips[1].visual.ken_burns == "subtle_zoom_out"

    def test_pace_motion_clips_ignore_ken_burns_suggestion(self, tmp_path, monkeypatch):
        """Motion clips have no ken_burns; agent's suggestion is silently dropped."""
        from obify.core.pace import PaceResult

        base = self._make_scene_base(tmp_path)
        (base / "assets" / "motion").mkdir(parents=True, exist_ok=True)
        (base / "assets" / "motion" / "m.mp4").write_bytes(b"x")
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "pace": "agent",
                        "visuals": [
                            {"type": "motion", "path": "assets/motion/m.mp4",
                             "description": "motion beat"},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 10.0)
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: _fake_transcription(),
        )

        def fake_strategy(scene, transcription, scene_duration, settings):
            # Agent improperly returns a ken_burns for the motion clip.
            return PaceResult(durations=[10.0], ken_burns=["slow_zoom_in"])

        monkeypatch.setattr(
            "obify.core.assembler.get_pace_strategy",
            lambda name: fake_strategy,
            raising=False,
        )

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        # MotionVisual has no ken_burns attr; just confirm the build succeeded
        # and the resulting visual is a MotionVisual.
        assert isinstance(clips[0].visual, MotionVisual)
        assert not hasattr(clips[0].visual, "ken_burns")
