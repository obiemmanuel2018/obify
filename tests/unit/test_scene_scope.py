from pathlib import Path

from obify.core.models import (
    AmbienceSettings,
    AudioSettings,
    MusicSettings,
    OutputSettings,
    Scene,
    SceneList,
    SoundEffectSettings,
)
from obify.core.scene_scope import scope_scene_list


def test_scope_scene_list_crops_overlapping_audio_with_source_offsets():
    scene_list = SceneList(
        title="Episode",
        slug="episode",
        output=OutputSettings(
            width=1920,
            height=1080,
            framerate=30,
            codec="h264",
        ),
        scenes=[
            Scene("scene_01", 0.0, 10.0, None, [], None),
            Scene("scene_02", 10.0, 5.0, None, [], "dissolve"),
        ],
        audio=AudioSettings(
            music=[MusicSettings(path=Path("music.mp3"), start_sec=0.0, duration_sec=30.0)],
            sound_effects=[
                SoundEffectSettings(path=Path("hit.mp3"), start_sec=12.0, duration_sec=2.0)
            ],
            ambience=[
                AmbienceSettings(path=Path("room.mp3"), start_sec=8.0, duration_sec=4.0)
            ],
        ),
        intro=None,
        outro=None,
    )

    scoped = scope_scene_list(scene_list, "scene_02")

    assert scoped.scenes[0].start_sec == 0.0
    assert scoped.scenes[0].transition_in is None
    assert scoped.audio.music[0].duration_sec == 5.0
    assert scoped.audio.music[0].source_offset_sec == 10.0
    assert scoped.audio.ambience[0].duration_sec == 2.0
    assert scoped.audio.ambience[0].source_offset_sec == 2.0
    assert scoped.audio.sound_effects[0].start_sec == 2.0
    assert scoped.audio.sound_effects[0].source_offset_sec == 0.0
