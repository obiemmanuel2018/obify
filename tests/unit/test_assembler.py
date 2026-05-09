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

    def test_two_implicit_clips_split_evenly(self, tmp_path, monkeypatch):
        """Two implicit clips each get half the scene duration."""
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

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals
        assert len(clips) == 2
        assert clips[0].duration_sec == pytest.approx(3.0)
        assert clips[1].duration_sec == pytest.approx(3.0)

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
# Task 4: cue → timestamp resolution tests
# ---------------------------------------------------------------------------

def _fake_transcription():
    """Return a Transcription with three words at known timestamps."""
    from obify.core.transcription import Transcription, Word
    return Transcription(words=[
        Word(start=0.0, end=0.5, text="Egypt"),
        Word(start=5.0, end=5.5, text="brick"),
        Word(start=20.0, end=20.5, text="Pharaoh"),
    ])


class TestCueResolution:
    """Tests for assembler cue-to-timestamp resolution (Task 4)."""

    def _make_scene_base(self, tmp_path: Path) -> Path:
        base = tmp_path / "video"
        (base / "assets" / "voiceover").mkdir(parents=True)
        (base / "assets" / "stills").mkdir(parents=True)
        (base / "assets" / "voiceover" / "s.mp3").write_bytes(b"x")
        for name in ("a.png", "b.png", "c.png", "d.png"):
            (base / "assets" / "stills" / name).write_bytes(b"x")
        return base

    def test_all_cued_clips_compute_durations_from_cue_spacing(
        self, tmp_path, monkeypatch
    ):
        """Three cued clips at 0s, 5s, 20s in a 60s scene → durations 5, 15, 40."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "scene-cued", "voiceover": "assets/voiceover/s.mp3",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png", "cue": "Egypt"},
                            {"type": "still", "path": "assets/stills/b.png", "cue": "brick"},
                            {"type": "still", "path": "assets/stills/c.png", "cue": "Pharaoh"},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 60.0)
        monkeypatch.setattr("obify.core.assembler.transcribe", lambda *a, **kw: _fake_transcription())

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals

        assert len(clips) == 3
        # cue at 0s → interval [0, 5) → 5s
        assert clips[0].duration_sec == pytest.approx(5.0)
        # cue at 5s → interval [5, 20) → 15s
        assert clips[1].duration_sec == pytest.approx(15.0)
        # cue at 20s → interval [20, 60) → 40s
        assert clips[2].duration_sec == pytest.approx(40.0)

    def test_cue_strings_propagate_into_visual_clips(self, tmp_path, monkeypatch):
        """The cue string is preserved in the resulting VisualClip.cue field."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png", "cue": "Egypt"},
                            {"type": "still", "path": "assets/stills/b.png", "cue": "brick"},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 60.0)
        monkeypatch.setattr("obify.core.assembler.transcribe", lambda *a, **kw: _fake_transcription())

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals

        assert clips[0].cue == "Egypt"
        assert clips[1].cue == "brick"

    def test_mixed_cued_and_implicit_clips_split_interval_evenly(
        self, tmp_path, monkeypatch
    ):
        """Cue@0 + implicit + Cue@20 + implicit in a 30s scene → [10, 10, 5, 5]."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png", "cue": "Egypt"},
                            {"type": "still", "path": "assets/stills/b.png"},
                            {"type": "still", "path": "assets/stills/c.png", "cue": "Pharaoh"},
                            {"type": "still", "path": "assets/stills/d.png"},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 30.0)
        monkeypatch.setattr("obify.core.assembler.transcribe", lambda *a, **kw: _fake_transcription())

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals

        assert len(clips) == 4
        # interval [0, 20): clip 0 (cue@0) + clip 1 (implicit) → 20/2 = 10 each
        assert clips[0].duration_sec == pytest.approx(10.0)
        assert clips[1].duration_sec == pytest.approx(10.0)
        # interval [20, 30): clip 2 (cue@20) + clip 3 (implicit) → 10/2 = 5 each
        assert clips[2].duration_sec == pytest.approx(5.0)
        assert clips[3].duration_sec == pytest.approx(5.0)

    def test_cue_not_found_raises_assembler_error(self, tmp_path, monkeypatch):
        """A cue that is absent from the transcription raises AssemblerError
        with a message that names the scene id and the missing cue text."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "scene-missing-cue", "voiceover": "assets/voiceover/s.mp3",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png", "cue": "nonexistent phrase"},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 10.0)
        monkeypatch.setattr("obify.core.assembler.transcribe", lambda *a, **kw: _fake_transcription())

        with pytest.raises(AssemblerError, match="scene-missing-cue"):
            assemble(base / "manifest.yaml")

    def test_no_cues_uses_existing_distribute_logic(self, tmp_path, monkeypatch):
        """A scene without any cues still uses the original duration distribution
        and does NOT call transcribe()."""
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
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 10.0)
        transcribe_called = []
        monkeypatch.setattr(
            "obify.core.assembler.transcribe",
            lambda *a, **kw: transcribe_called.append(True) or _fake_transcription(),
        )

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals

        assert transcribe_called == [], "transcribe() must not be called for cue-free scenes"
        assert clips[0].duration_sec == pytest.approx(5.0)
        assert clips[1].duration_sec == pytest.approx(5.0)

    def test_cue_first_clip_only_no_preceding_implicit_anchor(
        self, tmp_path, monkeypatch
    ):
        """When first clip has a cue, no spurious zero-duration slot is introduced."""
        base = self._make_scene_base(tmp_path)
        _write_manifest(base, {
            "version": 1, "title": "T", "slug": "t",
            "output": {"resolution": "1920x1080", "framerate": 30, "format": "mp4", "codec": "h264"},
            "scenes": [{"id": "s1", "voiceover": "assets/voiceover/s.mp3",
                        "visuals": [
                            {"type": "still", "path": "assets/stills/a.png", "cue": "Egypt"},
                            {"type": "still", "path": "assets/stills/b.png", "cue": "brick"},
                        ]}],
        })
        monkeypatch.setattr("obify.core.assembler.probe_duration_sec", lambda p: 10.0)
        monkeypatch.setattr("obify.core.assembler.transcribe", lambda *a, **kw: _fake_transcription())

        sl = assemble(base / "manifest.yaml")
        clips = sl.scenes[0].visuals

        assert len(clips) == 2
        # anchor[0]=(0, 0.0) implicit start, anchor[1]=(1, 5.0) cue at 5s (brick)...
        # Wait — clip 0 has cue "Egypt"@0.0 and clip 1 has cue "brick"@5.0.
        # anchors = [(0, 0.0), (1, 5.0)] then sentinel (2, 10.0)
        # interval [0, 5): clip 0 alone → 5s
        # interval [5, 10): clip 1 alone → 5s
        assert clips[0].duration_sec == pytest.approx(5.0)
        assert clips[1].duration_sec == pytest.approx(5.0)
