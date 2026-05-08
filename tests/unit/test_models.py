from pathlib import Path
from obify.core.models import (
    OutputSettings,
    StillVisual,
    MotionVisual,
    Scene,
    AudioSettings,
    MusicSettings,
    IntroOutro,
    SceneList,
)


def test_scene_with_still_visual():
    scene = Scene(
        id="scene-01",
        start_sec=0.0,
        duration_sec=4.5,
        voiceover_path=Path("/abs/vo.mp3"),
        visual=StillVisual(path=Path("/abs/img.png"), ken_burns=None),
        transition_in=None,
    )
    assert scene.id == "scene-01"
    assert scene.duration_sec == 4.5
    assert scene.visual.path == Path("/abs/img.png")


def test_scene_with_motion_visual():
    scene = Scene(
        id="scene-02",
        start_sec=4.5,
        duration_sec=6.2,
        voiceover_path=Path("/abs/vo.mp3"),
        visual=MotionVisual(path=Path("/abs/clip.mp4"), fit="loop"),
        transition_in="fade",
    )
    assert scene.visual.fit == "loop"
    assert scene.transition_in == "fade"


def test_scene_list_total_duration():
    scenes = [
        Scene(id="s1", start_sec=0.0, duration_sec=3.0,
              voiceover_path=Path("/x"),
              visual=StillVisual(path=Path("/y"), ken_burns=None),
              transition_in=None),
        Scene(id="s2", start_sec=3.0, duration_sec=2.0,
              voiceover_path=Path("/x"),
              visual=StillVisual(path=Path("/y"), ken_burns=None),
              transition_in=None),
    ]
    sl = SceneList(
        title="Test",
        slug="test",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=scenes,
        audio=AudioSettings(music=None, voiceover_gain_db=0.0),
        intro=None,
        outro=None,
    )
    assert sl.total_duration_sec == 5.0


def test_scene_list_total_duration_includes_intro_outro():
    scenes = [
        Scene(id="s1", start_sec=3.0, duration_sec=3.0,
              voiceover_path=Path("/x"),
              visual=StillVisual(path=Path("/y"), ken_burns=None),
              transition_in=None),
    ]
    sl = SceneList(
        title="Test",
        slug="test",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=scenes,
        audio=AudioSettings(music=None, voiceover_gain_db=0.0),
        intro=IntroOutro(visual_path=Path("/i"), duration_sec=3.0, voiceover_path=None),
        outro=IntroOutro(visual_path=Path("/o"), duration_sec=4.0, voiceover_path=None),
    )
    assert sl.total_duration_sec == 10.0  # 3 (intro) + 3 (scene) + 4 (outro)
