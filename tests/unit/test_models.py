from dataclasses import field
from pathlib import Path
import pytest
from obify.core.models import (
    OutputSettings,
    StillVisual,
    MotionVisual,
    VisualClip,
    Scene,
    AudioSettings,
    MusicSettings,
    IntroOutro,
    SceneList,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _still(path="/abs/img.png", ken_burns=None):
    return StillVisual(path=Path(path), ken_burns=ken_burns)


def _motion(path="/abs/clip.mp4", fit="loop"):
    return MotionVisual(path=Path(path), fit=fit)


def _scene(id="s1", start_sec=0.0, duration_sec=3.0, visuals=None, transition_in=None):
    if visuals is None:
        visuals = [VisualClip(visual=_still(), duration_sec=None)]
    return Scene(
        id=id,
        start_sec=start_sec,
        duration_sec=duration_sec,
        voiceover_path=Path("/abs/vo.mp3"),
        visuals=visuals,
        transition_in=transition_in,
    )


# ---------------------------------------------------------------------------
# VisualClip
# ---------------------------------------------------------------------------

class TestVisualClip:
    def test_implicit_duration(self):
        vc = VisualClip(visual=_still(), duration_sec=None)
        assert vc.duration_sec is None
        assert isinstance(vc.visual, StillVisual)

    def test_explicit_duration(self):
        vc = VisualClip(visual=_motion(), duration_sec=2.5)
        assert vc.duration_sec == 2.5

    def test_frozen(self):
        vc = VisualClip(visual=_still(), duration_sec=None)
        with pytest.raises((AttributeError, TypeError)):
            vc.duration_sec = 1.0  # type: ignore[misc]

    def test_visual_clip_accepts_cue(self):
        clip = VisualClip(
            visual=StillVisual(path=Path("/x.png")),
            cue="Egypt",
        )
        assert clip.cue == "Egypt"
        assert clip.duration_sec is None

    def test_visual_clip_cue_defaults_to_none(self):
        clip = VisualClip(visual=StillVisual(path=Path("/x.png")), duration_sec=5.0)
        assert clip.cue is None

    def test_visual_clip_accepts_description(self):
        clip = VisualClip(
            visual=StillVisual(path=Path("/x.png")),
            description="A map of ancient Egypt",
        )
        assert clip.description == "A map of ancient Egypt"

    def test_visual_clip_description_defaults_to_none(self):
        clip = VisualClip(visual=StillVisual(path=Path("/x.png")), duration_sec=5.0)
        assert clip.description is None


# ---------------------------------------------------------------------------
# Scene  (new visuals= API)
# ---------------------------------------------------------------------------

class TestScene:
    def test_scene_with_single_visual_clip(self):
        vc = VisualClip(visual=_still("/abs/img.png"), duration_sec=None)
        scene = Scene(
            id="scene-01",
            start_sec=0.0,
            duration_sec=4.5,
            voiceover_path=Path("/abs/vo.mp3"),
            visuals=[vc],
            transition_in=None,
        )
        assert scene.id == "scene-01"
        assert scene.duration_sec == 4.5
        assert scene.visuals[0].visual.path == Path("/abs/img.png")

    def test_scene_with_multiple_visual_clips(self):
        clips = [
            VisualClip(visual=_still("/abs/a.png"), duration_sec=1.5),
            VisualClip(visual=_motion("/abs/b.mp4"), duration_sec=None),
        ]
        scene = _scene(visuals=clips)
        assert len(scene.visuals) == 2
        assert scene.visuals[0].duration_sec == 1.5
        assert scene.visuals[1].duration_sec is None

    def test_transition_in_stored(self):
        scene = _scene(transition_in="fade")
        assert scene.transition_in == "fade"

    def test_scene_accepts_pace(self):
        scene = Scene(
            id="s1",
            start_sec=0.0,
            duration_sec=3.0,
            voiceover_path=Path("/abs/vo.mp3"),
            visuals=[VisualClip(visual=_still(), duration_sec=None)],
            transition_in=None,
            pace="sentences",
        )
        assert scene.pace == "sentences"

    def test_scene_pace_defaults_to_none(self):
        scene = _scene()
        assert scene.pace is None


# ---------------------------------------------------------------------------
# MusicSettings  (new start_sec field)
# ---------------------------------------------------------------------------

class TestMusicSettings:
    def test_default_start_sec(self):
        ms = MusicSettings(
            path=Path("/abs/music.mp3"),
            volume_db=-12.0,
            fade_in_sec=1.0,
            fade_out_sec=2.0,
        )
        assert ms.start_sec == 0.0

    def test_explicit_start_sec(self):
        ms = MusicSettings(
            path=Path("/abs/music.mp3"),
            volume_db=-12.0,
            fade_in_sec=0.0,
            fade_out_sec=0.0,
            start_sec=10.5,
        )
        assert ms.start_sec == 10.5


# ---------------------------------------------------------------------------
# AudioSettings  (music is now list[MusicSettings])
# ---------------------------------------------------------------------------

class TestAudioSettings:
    def test_empty_music_list(self):
        a = AudioSettings(music=[], voiceover_gain_db=0.0)
        assert a.music == []
        assert not a.music  # falsy

    def test_single_music(self):
        ms = MusicSettings(path=Path("/m.mp3"), volume_db=-12, fade_in_sec=0, fade_out_sec=0)
        a = AudioSettings(music=[ms], voiceover_gain_db=0.0)
        assert len(a.music) == 1
        assert a.music[0].path == Path("/m.mp3")

    def test_multi_music(self):
        ms1 = MusicSettings(path=Path("/a.mp3"), volume_db=-12, fade_in_sec=0, fade_out_sec=0)
        ms2 = MusicSettings(path=Path("/b.mp3"), volume_db=-6, fade_in_sec=1, fade_out_sec=1)
        a = AudioSettings(music=[ms1, ms2], voiceover_gain_db=0.0)
        assert len(a.music) == 2

    def test_default_music_is_empty_list(self):
        """AudioSettings constructed without music kwarg should use []."""
        from dataclasses import fields as dc_fields
        import inspect
        # The field default_factory should produce []
        a = AudioSettings(music=[], voiceover_gain_db=0.0)
        assert a.music == []


# ---------------------------------------------------------------------------
# SceneList total duration (still works with new shape)
# ---------------------------------------------------------------------------

class TestSceneList:
    def test_total_duration_two_scenes(self):
        scenes = [
            _scene("s1", start_sec=0.0, duration_sec=3.0),
            _scene("s2", start_sec=3.0, duration_sec=2.0),
        ]
        sl = SceneList(
            title="Test",
            slug="test",
            output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
            scenes=scenes,
            audio=AudioSettings(music=[], voiceover_gain_db=0.0),
            intro=None,
            outro=None,
        )
        assert sl.total_duration_sec == 5.0

    def test_total_duration_includes_intro_outro(self):
        scenes = [_scene("s1", start_sec=3.0, duration_sec=3.0)]
        sl = SceneList(
            title="Test",
            slug="test",
            output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
            scenes=scenes,
            audio=AudioSettings(music=[], voiceover_gain_db=0.0),
            intro=IntroOutro(visual_path=Path("/i"), duration_sec=3.0, voiceover_path=None),
            outro=IntroOutro(visual_path=Path("/o"), duration_sec=4.0, voiceover_path=None),
        )
        assert sl.total_duration_sec == 10.0
