from pathlib import Path

from obify.core.timeline import EditTimeline, TimelineClip, TimelineTrack, TimelineTransition
from obify.core.timeline_quality import check_timeline_quality


def _media(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return path


def _clip(
    tmp_path: Path,
    clip_id: str,
    *,
    start: float,
    end: float,
    kind: str = "video",
    track_type: str = "video",
    track: str = "video_main",
    scene_id: str = "scene_01",
) -> TimelineClip:
    return TimelineClip(
        id=clip_id,
        kind=kind,
        track_type=track_type,
        track=track,
        scene_id=scene_id,
        source_path=_media(tmp_path / f"{clip_id}.dat"),
        start_sec=start,
        end_sec=end,
    )


def test_timeline_quality_passes_complete_timeline(tmp_path: Path):
    video = _clip(tmp_path, "scene_01_clip_01", start=0.0, end=2.0)
    voiceover = _clip(
        tmp_path,
        "scene_01_voiceover",
        start=0.0,
        end=2.0,
        kind="voiceover",
        track_type="audio",
        track="audio_voiceover",
    )
    timeline = EditTimeline(
        title="Episode",
        slug="episode",
        duration_sec=2.0,
        video_tracks=(TimelineTrack(id="video_main", type="video", clips=(video,)),),
        audio_tracks=(
            TimelineTrack(id="audio_voiceover", type="audio", clips=(voiceover,), role="voiceover"),
        ),
    )

    report = check_timeline_quality(timeline)

    assert report.ok
    assert report.issues == ()
    assert report.to_dict()["summary"] == "OK: timeline is ready"


def test_timeline_quality_reports_missing_sources_and_visual_gaps(tmp_path: Path):
    video = TimelineClip(
        id="scene_01_clip_01",
        kind="video",
        track_type="video",
        track="video_main",
        scene_id="scene_01",
        source_path=tmp_path / "missing.png",
        start_sec=0.5,
        end_sec=2.0,
    )
    timeline = EditTimeline(
        title="Episode",
        slug="episode",
        duration_sec=3.0,
        video_tracks=(TimelineTrack(id="video_main", type="video", clips=(video,)),),
    )

    report = check_timeline_quality(timeline)

    assert not report.ok
    assert {issue.check for issue in report.errors} == {
        "missing_source",
        "visual_gap",
        "visual_tail_gap",
    }


def test_timeline_quality_reports_voiceover_overlap_and_bad_transition(tmp_path: Path):
    video = _clip(tmp_path, "scene_01_clip_01", start=0.0, end=3.0)
    voiceover_1 = _clip(
        tmp_path,
        "scene_01_voiceover",
        start=0.0,
        end=2.0,
        kind="voiceover",
        track_type="audio",
        track="audio_voiceover",
    )
    voiceover_2 = _clip(
        tmp_path,
        "scene_02_voiceover",
        start=1.5,
        end=3.0,
        kind="voiceover",
        track_type="audio",
        track="audio_voiceover",
        scene_id="scene_02",
    )
    timeline = EditTimeline(
        title="Episode",
        slug="episode",
        duration_sec=3.0,
        video_tracks=(TimelineTrack(id="video_main", type="video", clips=(video,)),),
        audio_tracks=(
            TimelineTrack(
                id="audio_voiceover",
                type="audio",
                clips=(voiceover_1, voiceover_2),
                role="voiceover",
            ),
        ),
        transitions=(
            TimelineTransition(
                id="bad_dissolve",
                type="dissolve",
                track="video_main",
                start_sec=1.0,
                duration_sec=0.0,
                from_clip_id="scene_01_clip_01",
                to_clip_id="missing_clip",
            ),
        ),
    )

    report = check_timeline_quality(timeline)

    assert not report.ok
    assert {issue.check for issue in report.errors} == {
        "transition_duration",
        "transition_reference",
        "voiceover_overlap",
    }


def test_timeline_quality_warns_for_cut_duration_and_marker_order(tmp_path: Path):
    video = _clip(tmp_path, "scene_01_clip_01", start=0.0, end=2.0)
    timeline = EditTimeline(
        title="Episode",
        slug="episode",
        duration_sec=2.0,
        video_tracks=(TimelineTrack(id="video_main", type="video", clips=(video,)),),
        transitions=(
            TimelineTransition(
                id="soft_cut",
                type="cut",
                track="video_main",
                start_sec=1.0,
                duration_sec=0.2,
                from_clip_id="scene_01_clip_01",
            ),
        ),
    )

    report = check_timeline_quality(timeline)

    assert report.ok
    assert [issue.check for issue in report.warnings] == ["transition_duration"]
