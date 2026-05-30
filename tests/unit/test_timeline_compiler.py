from pathlib import Path

import pytest

from obify.core.models import (
    AmbienceSettings,
    AudioMixSettings,
    AudioSettings,
    EditSettings,
    IntroOutro,
    MotionVisual,
    MusicSettings,
    OutputSettings,
    Scene,
    SceneList,
    SoundEffectSettings,
    StillVisual,
    VisualClip,
)
from obify.core.timeline_compiler import timeline_from_scene_list
from obify.core.timeline_compiler import inter_scene_transition_decision


def _scene_list(*, intro=None, outro=None, scenes=None, audio=None):
    return SceneList(
        title="Timeline Test",
        slug="timeline-test",
        output=OutputSettings(
            width=1920,
            height=1080,
            framerate=30,
            codec="h264",
            transition_dur_sec=0.4,
            style="cinematic",
            render_quality="master",
        ),
        scenes=scenes or [],
        audio=audio or AudioSettings(music=[], sound_effects=[], voiceover_gain_db=0.0),
        intro=intro,
        outro=outro,
    )


def test_timeline_from_scene_list_preserves_basic_scene_windows():
    scenes = [
        Scene(
            id="scene_01",
            start_sec=0.0,
            duration_sec=3.0,
            voiceover_path=Path("/assets/voiceover/scene-01.mp3"),
            visuals=[
                VisualClip(
                    id="scene_01_clip_01",
                    visual=StillVisual(path=Path("/assets/stills/scene-01.png"), ken_burns="slow_zoom_in"),
                    duration_sec=None,
                    shot_type="establishing",
                )
            ],
            transition_in="fade",
        ),
        Scene(
            id="scene_02",
            start_sec=3.0,
            duration_sec=4.0,
            voiceover_path=Path("/assets/voiceover/scene-02.mp3"),
            visuals=[
                VisualClip(
                    id="scene_02_clip_01",
                    visual=MotionVisual(path=Path("/assets/motion/scene-02.mp4"), fit="loop"),
                    duration_sec=2.5,
                ),
                VisualClip(
                    id="scene_02_clip_02",
                    visual=StillVisual(path=Path("/assets/stills/scene-02b.png"), ken_burns="hold"),
                    duration_sec=None,
                    edit=EditSettings(cut_style="delayed", hold_after_sec=0.6),
                ),
            ],
            transition_in="dissolve",
        ),
    ]

    timeline = timeline_from_scene_list(_scene_list(scenes=scenes))

    assert timeline.duration_sec == pytest.approx(7.0)
    video = timeline.video_tracks[0].clips
    assert [(clip.id, clip.kind, clip.start_sec, clip.end_sec) for clip in video] == [
        ("scene_01_clip_01", "video", 0.0, 3.0),
        ("scene_02_clip_01", "video", 3.0, 5.5),
        ("scene_02_clip_02", "video", 5.5, 6.4),
        ("scene_02_clip_02_hold", "hold", 6.4, 7.0),
    ]
    assert video[0].metadata["visual"]["type"] == "still"
    assert video[0].metadata["visual"]["ken_burns"] == "slow_zoom_in"
    assert video[2].metadata["edit"]["hold_after_sec"] == 0.6
    assert video[3].metadata["source_clip_id"] == "scene_02_clip_02"
    assert video[3].metadata["borrowed_from_clip_sec"] == 0.6

    voiceover = timeline.audio_tracks[0].clips
    assert [(clip.id, clip.start_sec, clip.end_sec) for clip in voiceover] == [
        ("scene_01_voiceover", 0.0, 3.0),
        ("scene_02_voiceover", 3.0, 7.0),
    ]

    assert [marker.id for marker in timeline.markers] == ["scene_01", "scene_02"]
    # First scene transition has no previous picture in the current renderer, so it is ignored.
    transitions = {transition.id: transition for transition in timeline.transitions}
    assert set(transitions) == {"scene_02_clip_01_to_02", "scene_02_transition_in"}
    assert transitions["scene_02_clip_01_to_02"].type == "dissolve"
    assert transitions["scene_02_clip_01_to_02"].start_sec == pytest.approx(5.3)
    assert transitions["scene_02_clip_01_to_02"].duration_sec == pytest.approx(0.4)
    assert transitions["scene_02_transition_in"].type == "dissolve"
    assert transitions["scene_02_transition_in"].from_clip_id == "scene_01_clip_01"
    assert transitions["scene_02_transition_in"].to_clip_id == "scene_02_clip_01"


def test_timeline_includes_intro_outro_and_silence_when_no_io_voiceover():
    scene = Scene(
        id="scene_01",
        start_sec=2.0,
        duration_sec=3.0,
        voiceover_path=Path("/assets/voiceover/scene-01.mp3"),
        visuals=[
            VisualClip(
                id="scene_01_clip_01",
                visual=StillVisual(path=Path("/assets/stills/scene-01.png")),
                duration_sec=None,
            )
        ],
        transition_in="fade",
    )
    timeline = timeline_from_scene_list(
        _scene_list(
            intro=IntroOutro(visual_path=Path("/assets/stills/intro.png"), duration_sec=2.0, voiceover_path=None),
            outro=IntroOutro(visual_path=Path("/assets/stills/outro.png"), duration_sec=4.0, voiceover_path=None),
            scenes=[scene],
        )
    )

    assert timeline.duration_sec == pytest.approx(9.0)
    assert [(clip.id, clip.start_sec, clip.end_sec) for clip in timeline.video_tracks[0].clips] == [
        ("intro_clip_01", 0.0, 2.0),
        ("scene_01_clip_01", 2.0, 5.0),
        ("outro_clip_01", 5.0, 9.0),
    ]
    assert [(clip.id, clip.kind, clip.start_sec, clip.end_sec) for clip in timeline.audio_tracks[0].clips] == [
        ("intro_voiceover_silence", "silence", 0.0, 2.0),
        ("scene_01_voiceover", "voiceover", 2.0, 5.0),
        ("outro_voiceover_silence", "silence", 5.0, 9.0),
    ]
    assert [marker.kind for marker in timeline.markers] == ["intro", "scene", "outro"]
    assert timeline.transitions[0].from_clip_id == "intro_clip_01"
    assert timeline.transitions[0].to_clip_id == "scene_01_clip_01"


def test_timeline_preserves_music_and_sfx_cues():
    scene = Scene(
        id="scene_01",
        start_sec=0.0,
        duration_sec=8.0,
        voiceover_path=Path("/assets/voiceover/scene-01.mp3"),
        visuals=[
            VisualClip(
                id="scene_01_clip_01",
                visual=StillVisual(path=Path("/assets/stills/scene-01.png")),
                duration_sec=None,
            )
        ],
        transition_in=None,
    )
    audio = AudioSettings(
        music=[
            MusicSettings(
                path=Path("/assets/music/bed.mp3"),
                mix=AudioMixSettings(role="score", base_gain_db=-8.0, ducked_gain_db=-22.0),
                start_scene_id="scene_01",
                end_scene_id="scene_01",
                timing_source="measured_voiceover",
                loop=True,
                start_sec=0.0,
                duration_sec=8.0,
            )
        ],
        sound_effects=[
            SoundEffectSettings(
                path=Path("/assets/sfx/wind.mp3"),
                mix=AudioMixSettings(role="ambient", base_gain_db=-12.0),
                start_clip_id="scene_01_clip_01",
                end_clip_id="scene_01_clip_01",
                timing_source="measured_visual_clip",
                loop=True,
                start_sec=1.5,
                duration_sec=2.0,
            )
        ],
        voiceover_gain_db=0.0,
    )

    timeline = timeline_from_scene_list(_scene_list(scenes=[scene], audio=audio))

    tracks = {track.id: track for track in timeline.audio_tracks}
    music = tracks["audio_music"].clips[0]
    sfx = tracks["audio_sfx"].clips[0]

    assert music.kind == "music"
    assert music.start_sec == pytest.approx(0.0)
    assert music.end_sec == pytest.approx(8.0)
    assert music.timing_source == "measured_voiceover"
    assert music.metadata["loop"] is True
    assert music.metadata["start_scene_id"] == "scene_01"
    assert music.metadata["mix"]["ducked_gain_db"] == -22.0

    assert sfx.kind == "sfx"
    assert sfx.start_sec == pytest.approx(1.5)
    assert sfx.end_sec == pytest.approx(3.5)
    assert sfx.timing_source == "measured_visual_clip"
    assert sfx.metadata["start_clip_id"] == "scene_01_clip_01"


def test_timeline_audio_first_starts_next_scene_music_and_sfx_before_picture():
    scenes = [
        Scene(
            id="scene_01",
            start_sec=0.0,
            duration_sec=3.0,
            voiceover_path=Path("/assets/voiceover/scene-01.mp3"),
            visuals=[
                VisualClip(
                    id="scene_01_clip_01",
                    visual=StillVisual(path=Path("/assets/stills/a.png")),
                    duration_sec=None,
                )
            ],
            transition_in=None,
        ),
        Scene(
            id="scene_02",
            start_sec=3.0,
            duration_sec=4.0,
            voiceover_path=Path("/assets/voiceover/scene-02.mp3"),
            visuals=[
                VisualClip(
                    id="scene_02_clip_01",
                    visual=StillVisual(path=Path("/assets/stills/b.png")),
                    duration_sec=None,
                    edit=EditSettings(cut_style="audio_first"),
                )
            ],
            transition_in="dissolve",
        ),
    ]
    audio = AudioSettings(
        music=[
            MusicSettings(
                path=Path("/assets/music/scene-02-bed.mp3"),
                start_scene_id="scene_02",
                start_sec=3.0,
                duration_sec=4.0,
            )
        ],
        sound_effects=[
            SoundEffectSettings(
                path=Path("/assets/sfx/door.mp3"),
                start_clip_id="scene_02_clip_01",
                start_sec=3.0,
                duration_sec=1.0,
            )
        ],
        voiceover_gain_db=0.0,
    )

    timeline = timeline_from_scene_list(_scene_list(scenes=scenes, audio=audio))

    tracks = {track.id: track for track in timeline.audio_tracks}
    music = tracks["audio_music"].clips[0]
    sfx = tracks["audio_sfx"].clips[0]

    assert music.start_sec == pytest.approx(2.5)
    assert music.end_sec == pytest.approx(7.0)
    assert music.metadata["j_cut"]["boundary_sec"] == 3.0
    assert music.metadata["j_cut"]["lead_sec"] == 0.5
    assert music.metadata["j_cut"]["scene_id"] == "scene_02"

    assert sfx.start_sec == pytest.approx(2.5)
    assert sfx.end_sec == pytest.approx(4.0)
    assert sfx.metadata["j_cut"]["original_start_sec"] == 3.0


def test_timeline_picture_first_extends_previous_scene_music_and_sfx_after_picture_cut():
    scenes = [
        Scene(
            id="scene_01",
            start_sec=0.0,
            duration_sec=3.0,
            voiceover_path=Path("/assets/voiceover/scene-01.mp3"),
            visuals=[
                VisualClip(
                    id="scene_01_clip_01",
                    visual=StillVisual(path=Path("/assets/stills/a.png")),
                    duration_sec=None,
                )
            ],
            transition_in=None,
        ),
        Scene(
            id="scene_02",
            start_sec=3.0,
            duration_sec=4.0,
            voiceover_path=Path("/assets/voiceover/scene-02.mp3"),
            visuals=[
                VisualClip(
                    id="scene_02_clip_01",
                    visual=StillVisual(path=Path("/assets/stills/b.png")),
                    duration_sec=None,
                    edit=EditSettings(cut_style="picture_first"),
                )
            ],
            transition_in="dissolve",
        ),
    ]
    audio = AudioSettings(
        music=[
            MusicSettings(
                path=Path("/assets/music/scene-01-bed.mp3"),
                end_scene_id="scene_01",
                start_sec=0.0,
                duration_sec=3.0,
            )
        ],
        sound_effects=[
            SoundEffectSettings(
                path=Path("/assets/sfx/wind-tail.mp3"),
                end_clip_id="scene_01_clip_01",
                start_sec=2.0,
                duration_sec=1.0,
            )
        ],
        voiceover_gain_db=0.0,
    )

    timeline = timeline_from_scene_list(_scene_list(scenes=scenes, audio=audio))

    tracks = {track.id: track for track in timeline.audio_tracks}
    music = tracks["audio_music"].clips[0]
    sfx = tracks["audio_sfx"].clips[0]

    assert music.start_sec == pytest.approx(0.0)
    assert music.end_sec == pytest.approx(3.5)
    assert music.metadata["l_cut"]["boundary_sec"] == 3.0
    assert music.metadata["l_cut"]["tail_sec"] == 0.5
    assert music.metadata["l_cut"]["scene_id"] == "scene_01"

    assert sfx.start_sec == pytest.approx(2.0)
    assert sfx.end_sec == pytest.approx(3.5)
    assert sfx.metadata["l_cut"]["original_end_sec"] == 3.0


def test_timeline_places_ambience_on_first_class_track_with_scene_lead_and_tail():
    scenes = [
        Scene(
            id="scene_01",
            start_sec=0.0,
            duration_sec=3.0,
            voiceover_path=Path("/assets/voiceover/scene-01.mp3"),
            visuals=[
                VisualClip(
                    id="scene_01_clip_01",
                    visual=StillVisual(path=Path("/assets/stills/a.png")),
                    duration_sec=None,
                )
            ],
            transition_in=None,
        ),
        Scene(
            id="scene_02",
            start_sec=3.0,
            duration_sec=4.0,
            voiceover_path=Path("/assets/voiceover/scene-02.mp3"),
            visuals=[
                VisualClip(
                    id="scene_02_clip_01",
                    visual=StillVisual(path=Path("/assets/stills/b.png")),
                    duration_sec=None,
                )
            ],
            transition_in="dissolve",
        ),
    ]
    audio = AudioSettings(
        ambience=[
            AmbienceSettings(
                path=Path("/assets/ambience/dry-wind.mp3"),
                mix=AudioMixSettings(role="ambient", base_gain_db=-18.0),
                start_scene_id="scene_02",
                end_scene_id="scene_02",
                timing_source="measured_voiceover",
                loop=True,
                start_sec=2.25,
                duration_sec=5.0,
                starts_before_scene_sec=0.75,
                ends_after_scene_sec=0.25,
            )
        ],
        voiceover_gain_db=0.0,
    )

    timeline = timeline_from_scene_list(_scene_list(scenes=scenes, audio=audio))

    ambience_track = next(track for track in timeline.audio_tracks if track.id == "audio_ambience")
    ambience = ambience_track.clips[0]

    assert ambience.kind == "ambience"
    assert ambience.start_sec == pytest.approx(2.25)
    assert ambience.end_sec == pytest.approx(7.0)
    assert ambience.metadata["start_scene_id"] == "scene_02"
    assert ambience.metadata["starts_before_scene_sec"] == 0.75
    assert ambience.metadata["ends_after_scene_sec"] == 0.25


def test_timeline_records_within_scene_transition_grammar():
    scene = Scene(
        id="scene_01",
        start_sec=0.0,
        duration_sec=6.0,
        voiceover_path=Path("/assets/voiceover/scene-01.mp3"),
        visuals=[
            VisualClip(
                id="scene_01_clip_01",
                visual=StillVisual(path=Path("/assets/stills/a.png")),
                duration_sec=2.0,
                shot_type="closeup",
            ),
            VisualClip(
                id="scene_01_clip_02",
                visual=StillVisual(path=Path("/assets/stills/b.png")),
                duration_sec=2.0,
                shot_type="detail",
                edit=EditSettings(cut_style="picture_first"),
            ),
            VisualClip(
                id="scene_01_clip_03",
                visual=StillVisual(path=Path("/assets/stills/c.png")),
                duration_sec=2.0,
                edit=EditSettings(cut_style="hard"),
            ),
        ],
        transition_in=None,
    )

    timeline = timeline_from_scene_list(_scene_list(scenes=[scene]))

    assert [(item.id, item.type, item.start_sec, item.duration_sec) for item in timeline.transitions] == [
        ("scene_01_clip_01_to_02", "wipe_left", 1.8, 0.4),
        ("scene_01_clip_02_to_03", "cut", 4.0, 0.0),
    ]
    assert timeline.transitions[1].metadata["source"] == "visual.edit"


def test_timeline_hold_after_borrows_from_visual_duration_without_extending_scene():
    scene = Scene(
        id="scene_01",
        start_sec=0.0,
        duration_sec=5.0,
        voiceover_path=Path("/assets/voiceover/scene-01.mp3"),
        visuals=[
            VisualClip(
                id="scene_01_clip_01",
                visual=StillVisual(path=Path("/assets/stills/a.png")),
                duration_sec=5.0,
                edit=EditSettings(hold_after_sec=1.25),
            ),
        ],
        transition_in=None,
    )

    timeline = timeline_from_scene_list(_scene_list(scenes=[scene]))

    assert timeline.duration_sec == pytest.approx(5.0)
    assert [(clip.id, clip.kind, clip.start_sec, clip.end_sec) for clip in timeline.video_tracks[0].clips] == [
        ("scene_01_clip_01", "video", 0.0, 3.75),
        ("scene_01_clip_01_hold", "hold", 3.75, 5.0),
    ]


def test_timeline_silence_after_creates_intentional_silence_track():
    scene = Scene(
        id="scene_01",
        start_sec=0.0,
        duration_sec=5.0,
        voiceover_path=Path("/assets/voiceover/scene-01.mp3"),
        visuals=[
            VisualClip(
                id="scene_01_clip_01",
                visual=StillVisual(path=Path("/assets/stills/a.png")),
                duration_sec=5.0,
                edit=EditSettings(silence_after_sec=0.75),
            ),
        ],
        transition_in=None,
    )

    timeline = timeline_from_scene_list(_scene_list(scenes=[scene]))

    silence_track = next(track for track in timeline.audio_tracks if track.id == "audio_silence")
    assert [(clip.id, clip.kind, clip.start_sec, clip.end_sec) for clip in silence_track.clips] == [
        ("scene_01_clip_01_silence_after", "silence", 4.25, 5.0),
    ]
    assert silence_track.clips[0].metadata["source_clip_id"] == "scene_01_clip_01"
    assert silence_track.clips[0].metadata["borrowed_from_clip_sec"] == 0.75


def test_timeline_records_threshold_transition_fallback_as_cut():
    scene = Scene(
        id="scene_01",
        start_sec=0.0,
        duration_sec=5.05,
        voiceover_path=Path("/assets/voiceover/scene-01.mp3"),
        visuals=[
            VisualClip(
                id="scene_01_clip_01",
                visual=StillVisual(path=Path("/assets/stills/a.png")),
                duration_sec=5.0,
            ),
            VisualClip(
                id="scene_01_clip_02",
                visual=StillVisual(path=Path("/assets/stills/b.png")),
                duration_sec=0.05,
            ),
        ],
        transition_in=None,
    )

    timeline = timeline_from_scene_list(_scene_list(scenes=[scene]))

    transition = timeline.transitions[0]
    assert transition.type == "cut"
    assert transition.duration_sec == 0.0
    assert transition.start_sec == pytest.approx(5.0)
    assert transition.metadata["requested_type"] == "dissolve"
    assert transition.metadata["fallback"] == "duration_below_threshold"


def test_inter_scene_transition_decision_clamps_and_falls_back():
    assert inter_scene_transition_decision(
        "fade",
        previous_duration_sec=3.0,
        scene_duration_sec=4.0,
        default_duration_sec=0.5,
    ) == ("fade", 0.5, {})

    assert inter_scene_transition_decision(
        "dissolve",
        previous_duration_sec=0.05,
        scene_duration_sec=4.0,
        default_duration_sec=0.5,
    ) == (
        "cut",
        0.0,
        {"requested_type": "dissolve", "fallback": "duration_below_threshold"},
    )


def test_timeline_clips_audio_cues_to_total_duration():
    scene = Scene(
        id="scene_01",
        start_sec=0.0,
        duration_sec=5.0,
        voiceover_path=Path("/assets/voiceover/scene-01.mp3"),
        visuals=[
            VisualClip(
                id="scene_01_clip_01",
                visual=StillVisual(path=Path("/assets/stills/scene-01.png")),
                duration_sec=None,
            )
        ],
        transition_in=None,
    )
    audio = AudioSettings(
        music=[
            MusicSettings(
                path=Path("/assets/music/long.mp3"),
                volume_db=-12.0,
                start_sec=3.0,
                duration_sec=10.0,
            )
        ],
        voiceover_gain_db=0.0,
    )

    timeline = timeline_from_scene_list(_scene_list(scenes=[scene], audio=audio))

    music_track = next(track for track in timeline.audio_tracks if track.id == "audio_music")
    assert music_track.clips[0].start_sec == pytest.approx(3.0)
    assert music_track.clips[0].end_sec == pytest.approx(5.0)


def test_timeline_export_has_output_metadata():
    scene = Scene(
        id="scene_01",
        start_sec=0.0,
        duration_sec=2.0,
        voiceover_path=Path("/assets/voiceover/scene-01.mp3"),
        visuals=[
            VisualClip(
                id="scene_01_clip_01",
                visual=StillVisual(path=Path("/assets/stills/scene-01.png")),
                duration_sec=None,
            )
        ],
        transition_in=None,
    )

    exported = timeline_from_scene_list(_scene_list(scenes=[scene])).to_dict()

    assert exported["title"] == "Timeline Test"
    assert exported["metadata"]["output"]["framerate"] == 30
    assert exported["metadata"]["output"]["style"] == "cinematic"
    assert exported["metadata"]["output"]["render_quality"] == "master"
