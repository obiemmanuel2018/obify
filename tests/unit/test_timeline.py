from pathlib import Path

import pytest

from obify.core.timeline import (
    EditTimeline,
    EditTimelineError,
    TimelineClip,
    TimelineMarker,
    TimelineTrack,
    TimelineTransition,
)


def test_timeline_clip_duration_and_dict_export():
    clip = TimelineClip(
        id="scene_01_clip_01",
        kind="video",
        track_type="video",
        track="video_main",
        scene_id="scene_01",
        source_path=Path("/assets/stills/scene-01.png"),
        start_sec=1.25,
        end_sec=4.75,
        role="establishing",
        timing_source="manifest",
        metadata={"shot_type": "establishing"},
    )

    assert clip.duration_sec == 3.5
    assert clip.to_dict() == {
        "id": "scene_01_clip_01",
        "kind": "video",
        "track_type": "video",
        "track": "video_main",
        "start_sec": 1.25,
        "end_sec": 4.75,
        "scene_id": "scene_01",
        "source_path": "/assets/stills/scene-01.png",
        "source_start_sec": 0.0,
        "role": "establishing",
        "timing_source": "manifest",
        "metadata": {"shot_type": "establishing"},
    }


def test_hold_and_silence_clips_do_not_require_source_path():
    hold = TimelineClip(
        id="scene_01_hold",
        kind="hold",
        track_type="video",
        track="video_main",
        start_sec=4.0,
        end_sec=4.5,
    )
    silence = TimelineClip(
        id="scene_01_silence",
        kind="silence",
        track_type="audio",
        track="audio_voiceover",
        start_sec=4.0,
        end_sec=4.5,
    )

    assert hold.duration_sec == 0.5
    assert silence.duration_sec == 0.5


def test_media_clip_requires_source_path():
    with pytest.raises(EditTimelineError, match="requires source_path"):
        TimelineClip(
            id="voiceover_01",
            kind="voiceover",
            track_type="audio",
            track="audio_voiceover",
            start_sec=0.0,
            end_sec=3.0,
        )


def test_track_rejects_clip_assigned_to_different_track():
    clip = TimelineClip(
        id="clip_01",
        kind="video",
        track_type="video",
        track="video_main",
        source_path=Path("/clip.png"),
        start_sec=0.0,
        end_sec=1.0,
    )

    with pytest.raises(EditTimelineError, match="assigned to"):
        TimelineTrack(id="video_alt", type="video", clips=(clip,))


def test_edit_timeline_contains_tracks_transitions_and_markers():
    video = TimelineClip(
        id="scene_01_clip_01",
        kind="video",
        track_type="video",
        track="video_main",
        scene_id="scene_01",
        source_path=Path("/assets/stills/scene-01.png"),
        start_sec=0.0,
        end_sec=5.0,
        timing_source="measured_voiceover",
    )
    voiceover = TimelineClip(
        id="scene_01_vo",
        kind="voiceover",
        track_type="audio",
        track="audio_voiceover",
        scene_id="scene_01",
        source_path=Path("/assets/voiceover/scene-01.mp3"),
        start_sec=0.0,
        end_sec=5.0,
        timing_source="measured_voiceover",
    )
    timeline = EditTimeline(
        title="Episode",
        slug="episode",
        duration_sec=5.0,
        video_tracks=(TimelineTrack(id="video_main", type="video", clips=(video,)),),
        audio_tracks=(TimelineTrack(id="audio_voiceover", type="audio", clips=(voiceover,)),),
        transitions=(
            TimelineTransition(
                id="scene_01_in",
                type="fade",
                track="video_main",
                start_sec=0.0,
                duration_sec=0.25,
                to_clip_id="scene_01_clip_01",
            ),
        ),
        markers=(
            TimelineMarker(
                id="scene_01",
                scene_id="scene_01",
                start_sec=0.0,
                label="Scene 01",
            ),
        ),
    )

    assert timeline.clips() == (video, voiceover)
    exported = timeline.to_dict()
    assert exported["duration_sec"] == 5.0
    assert exported["video_tracks"][0]["clips"][0]["source_path"] == "/assets/stills/scene-01.png"
    assert exported["audio_tracks"][0]["clips"][0]["source_path"] == "/assets/voiceover/scene-01.mp3"


def test_timeline_rejects_duplicate_track_ids():
    with pytest.raises(EditTimelineError, match="duplicate timeline track id"):
        EditTimeline(
            title="Episode",
            slug="episode",
            duration_sec=5.0,
            video_tracks=(TimelineTrack(id="main", type="video"),),
            audio_tracks=(TimelineTrack(id="main", type="audio"),),
        )


def test_timeline_rejects_clip_past_duration():
    clip = TimelineClip(
        id="clip_01",
        kind="video",
        track_type="video",
        track="video_main",
        source_path=Path("/clip.png"),
        start_sec=4.0,
        end_sec=6.0,
    )

    with pytest.raises(EditTimelineError, match="ends after timeline duration"):
        EditTimeline(
            title="Episode",
            slug="episode",
            duration_sec=5.0,
            video_tracks=(TimelineTrack(id="video_main", type="video", clips=(clip,)),),
        )


def test_timeline_rejects_transition_for_unknown_track():
    with pytest.raises(EditTimelineError, match="unknown track"):
        EditTimeline(
            title="Episode",
            slug="episode",
            duration_sec=5.0,
            transitions=(
                TimelineTransition(
                    id="tx_01",
                    type="dissolve",
                    track="video_main",
                    start_sec=1.0,
                    duration_sec=0.3,
                ),
            ),
        )
