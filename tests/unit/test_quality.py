import json
from pathlib import Path

from obify.core.models import (
    AmbienceSettings,
    AudioSettings,
    MusicSettings,
    OutputSettings,
    Scene,
    SceneList,
    SoundEffectSettings,
    StillVisual,
    VisualClip,
)
from obify.core.quality import (
    create_quality_preview_artifacts,
    cue_alignment_state,
    default_quality_preview_dir,
    default_quality_report_path,
    inspect_output,
    write_quality_report,
)


def _scene_list() -> SceneList:
    scene = Scene(
        id="s0",
        start_sec=0.0,
        duration_sec=5.0,
        voiceover_path=Path("/abs/vo.mp3"),
        visuals=[VisualClip(visual=StillVisual(path=Path("/abs/img.png")), duration_sec=5.0)],
        transition_in=None,
    )
    return SceneList(
        title="T",
        slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=[scene],
        audio=AudioSettings(),
        intro=None,
        outro=None,
    )


def test_inspect_output_passes_expected_media(monkeypatch, tmp_path: Path):
    out = tmp_path / "out.mp4"
    out.write_bytes(b"x" * 32768)

    def fake_run(cmd, capture_output, text, **kwargs):
        class Result:
            returncode = 0
            if cmd[0] == "ffprobe":
                stderr = ""
                stdout = json.dumps({
                    "format": {"duration": "5.02", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
                    "streams": [
                        {
                            "codec_type": "video",
                            "codec_name": "h264",
                            "width": 1920,
                            "height": 1080,
                            "avg_frame_rate": "30/1",
                            "pix_fmt": "yuv420p",
                            "duration": "5.02",
                            "bit_rate": "6000000",
                        },
                        {
                            "codec_type": "audio",
                            "codec_name": "aac",
                            "duration": "5.02",
                            "bit_rate": "192000",
                        },
                    ],
                })
            else:
                stdout = ""
                stderr = "mean_volume: -20.0 dB\nmax_volume: -3.0 dB\n"
        return Result()

    monkeypatch.setattr("obify.core.quality.subprocess.run", fake_run)
    report = inspect_output(out, _scene_list())
    assert report.ok
    assert report.preview is not None
    assert report.preview["timeline"]["visual_clips"] == 1
    assert report.preview["video"]["bitrate"] == "6.00 Mbps"
    assert next(check for check in report.checks if check.name == "video_bitrate").ok


def test_inspect_output_reports_resolution_failure(monkeypatch, tmp_path: Path):
    out = tmp_path / "out.mp4"
    out.write_bytes(b"x" * 32768)

    def fake_run(cmd, capture_output, text, **kwargs):
        class Result:
            returncode = 0
            if cmd[0] == "ffprobe":
                stderr = ""
                stdout = json.dumps({
                    "format": {"duration": "5.0", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
                    "streams": [
                        {
                            "codec_type": "video",
                            "codec_name": "h264",
                            "width": 1280,
                            "height": 720,
                            "avg_frame_rate": "30/1",
                            "pix_fmt": "yuv420p",
                        },
                        {"codec_type": "audio", "codec_name": "aac"},
                    ],
                })
            else:
                stdout = ""
                stderr = "mean_volume: -20.0 dB\nmax_volume: -3.0 dB\n"
        return Result()

    monkeypatch.setattr("obify.core.quality.subprocess.run", fake_run)
    report = inspect_output(out, _scene_list())
    assert not report.ok
    assert [failure.name for failure in report.failures()] == ["resolution"]


def test_inspect_output_warns_about_black_frames(monkeypatch, tmp_path: Path):
    out = tmp_path / "out.mp4"
    out.write_bytes(b"x" * 32768)

    def fake_run(cmd, capture_output, text, **kwargs):
        class Result:
            returncode = 0
            if cmd[0] == "ffprobe":
                stderr = ""
                stdout = json.dumps({
                    "format": {"duration": "5.0", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
                    "streams": [
                        {
                            "codec_type": "video",
                            "codec_name": "h264",
                            "width": 1920,
                            "height": 1080,
                            "avg_frame_rate": "30/1",
                            "pix_fmt": "yuv420p",
                        },
                        {"codec_type": "audio", "codec_name": "aac"},
                    ],
                })
            elif "blackdetect=d=0.5:pix_th=0.10" in cmd:
                stdout = ""
                stderr = (
                    "black_start:1 black_end:2.2 black_duration:1.2\n"
                    "mean_volume: -20.0 dB\nmax_volume: -3.0 dB\n"
                )
            elif any("signalstats,metadata=print" in part for part in cmd):
                stdout = ""
                stderr = "lavfi.signalstats.YAVG:1.8\nlavfi.signalstats.YAVG:2.0\n"
            else:
                stdout = ""
                stderr = ""
        return Result()

    monkeypatch.setattr("obify.core.quality.subprocess.run", fake_run)
    report = inspect_output(out, _scene_list())
    assert report.ok
    black_check = next(check for check in report.checks if check.name == "black_frames")
    assert not black_check.ok
    assert black_check.severity == "warning"
    assert black_check.detail == "1.00-2.20s (1.20s)"


def test_inspect_output_accepts_designed_dark_segments(monkeypatch, tmp_path: Path):
    out = tmp_path / "out.mp4"
    out.write_bytes(b"x" * 32768)

    def fake_run(cmd, capture_output, text, **kwargs):
        class Result:
            returncode = 0
            if cmd[0] == "ffprobe":
                stderr = ""
                stdout = json.dumps({
                    "format": {"duration": "5.0", "format_name": "mov,mp4,m4a,3gp2,mj2"},
                    "streams": [
                        {
                            "codec_type": "video",
                            "codec_name": "h264",
                            "width": 1920,
                            "height": 1080,
                            "avg_frame_rate": "30/1",
                            "pix_fmt": "yuv420p",
                        },
                        {"codec_type": "audio", "codec_name": "aac"},
                    ],
                })
            elif "blackdetect=d=0.5:pix_th=0.10" in cmd:
                stdout = ""
                stderr = (
                    "black_start:1 black_end:2.2 black_duration:1.2\n"
                    "mean_volume: -20.0 dB\nmax_volume: -3.0 dB\n"
                )
            elif any("signalstats,metadata=print" in part for part in cmd):
                stdout = ""
                stderr = "lavfi.signalstats.YAVG:9.2\nlavfi.signalstats.YAVG:10.1\n"
            else:
                stdout = ""
                stderr = ""
        return Result()

    monkeypatch.setattr("obify.core.quality.subprocess.run", fake_run)
    report = inspect_output(out, _scene_list())

    assert report.ok
    black_check = next(check for check in report.checks if check.name == "black_frames")
    assert black_check.ok
    assert black_check.detail == "none >= 0.5s"


def test_inspect_output_ignores_edge_black_from_master_fades(monkeypatch, tmp_path: Path):
    out = tmp_path / "out.mp4"
    out.write_bytes(b"x" * 32768)

    def fake_run(cmd, capture_output, text, **kwargs):
        class Result:
            returncode = 0
            if cmd[0] == "ffprobe":
                stderr = ""
                stdout = json.dumps({
                    "format": {"duration": "5.0", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
                    "streams": [
                        {
                            "codec_type": "video",
                            "codec_name": "h264",
                            "width": 1920,
                            "height": 1080,
                            "avg_frame_rate": "30/1",
                            "pix_fmt": "yuv420p",
                        },
                        {"codec_type": "audio", "codec_name": "aac"},
                    ],
                })
            else:
                stdout = ""
                stderr = (
                    "black_start:0 black_end:0.42 black_duration:0.42\n"
                    "black_start:4.55 black_end:5.0 black_duration:0.45\n"
                    "mean_volume: -20.0 dB\nmax_volume: -3.0 dB\n"
                )
        return Result()

    monkeypatch.setattr("obify.core.quality.subprocess.run", fake_run)
    report = inspect_output(out, _scene_list())

    assert report.ok
    black_check = next(check for check in report.checks if check.name == "black_frames")
    assert black_check.ok
    assert black_check.detail == "none >= 0.5s"


def test_inspect_output_warns_about_low_video_bitrate(monkeypatch, tmp_path: Path):
    out = tmp_path / "out.mp4"
    out.write_bytes(b"x" * 32768)

    def fake_run(cmd, capture_output, text, **kwargs):
        class Result:
            returncode = 0
            if cmd[0] == "ffprobe":
                stderr = ""
                stdout = json.dumps({
                    "format": {
                        "duration": "5.0",
                        "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
                        "bit_rate": "900000",
                    },
                    "streams": [
                        {
                            "codec_type": "video",
                            "codec_name": "h264",
                            "width": 1920,
                            "height": 1080,
                            "avg_frame_rate": "30/1",
                            "pix_fmt": "yuv420p",
                        },
                        {"codec_type": "audio", "codec_name": "aac"},
                    ],
                })
            else:
                stdout = ""
                stderr = "mean_volume: -20.0 dB\nmax_volume: -3.0 dB\n"
        return Result()

    monkeypatch.setattr("obify.core.quality.subprocess.run", fake_run)
    report = inspect_output(out, _scene_list())

    assert report.ok
    bitrate_check = next(check for check in report.checks if check.name == "video_bitrate")
    assert not bitrate_check.ok
    assert bitrate_check.severity == "warning"
    assert report.preview is not None
    assert report.preview["attention"][0]["name"] == "video_bitrate"


def test_inspect_output_reports_clipped_audio(monkeypatch, tmp_path: Path):
    out = tmp_path / "out.mp4"
    out.write_bytes(b"x" * 32768)

    def fake_run(cmd, capture_output, text, **kwargs):
        class Result:
            returncode = 0
            if cmd[0] == "ffprobe":
                stderr = ""
                stdout = json.dumps({
                    "format": {"duration": "5.0", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
                    "streams": [
                        {
                            "codec_type": "video",
                            "codec_name": "h264",
                            "width": 1920,
                            "height": 1080,
                            "avg_frame_rate": "30/1",
                            "pix_fmt": "yuv420p",
                        },
                        {"codec_type": "audio", "codec_name": "aac"},
                    ],
                })
            else:
                stdout = ""
                stderr = "mean_volume: -12.0 dB\nmax_volume: 0.0 dB\n"
        return Result()

    monkeypatch.setattr("obify.core.quality.subprocess.run", fake_run)
    report = inspect_output(out, _scene_list())
    assert not report.ok
    assert [failure.name for failure in report.failures()] == ["audio_peak"]


def test_inspect_output_reports_tiny_file(monkeypatch, tmp_path: Path):
    out = tmp_path / "out.mp4"
    out.write_bytes(b"x" * 128)

    def fake_run(cmd, capture_output, text, **kwargs):
        class Result:
            returncode = 0
            if cmd[0] == "ffprobe":
                stderr = ""
                stdout = json.dumps({
                    "format": {"duration": "5.0", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
                    "streams": [
                        {
                            "codec_type": "video",
                            "codec_name": "h264",
                            "width": 1920,
                            "height": 1080,
                            "avg_frame_rate": "30/1",
                            "pix_fmt": "yuv420p",
                        },
                        {"codec_type": "audio", "codec_name": "aac"},
                    ],
                })
            else:
                stdout = ""
                stderr = "mean_volume: -20.0 dB\nmax_volume: -3.0 dB\n"
        return Result()

    monkeypatch.setattr("obify.core.quality.subprocess.run", fake_run)
    report = inspect_output(out, _scene_list())
    assert not report.ok
    assert "output_size" in [failure.name for failure in report.failures()]


def test_inspect_output_reports_silent_audio(monkeypatch, tmp_path: Path):
    out = tmp_path / "out.mp4"
    out.write_bytes(b"x" * 32768)

    def fake_run(cmd, capture_output, text, **kwargs):
        class Result:
            returncode = 0
            if cmd[0] == "ffprobe":
                stderr = ""
                stdout = json.dumps({
                    "format": {"duration": "5.0", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
                    "streams": [
                        {
                            "codec_type": "video",
                            "codec_name": "h264",
                            "width": 1920,
                            "height": 1080,
                            "avg_frame_rate": "30/1",
                            "pix_fmt": "yuv420p",
                        },
                        {"codec_type": "audio", "codec_name": "aac"},
                    ],
                })
            else:
                stdout = ""
                stderr = "mean_volume: -60.0 dB\nmax_volume: -50.0 dB\n"
        return Result()

    monkeypatch.setattr("obify.core.quality.subprocess.run", fake_run)
    report = inspect_output(out, _scene_list())
    assert not report.ok
    assert "audio_silence" in [failure.name for failure in report.failures()]


def test_write_quality_report(monkeypatch, tmp_path: Path):
    out = tmp_path / "out.mp4"
    out.write_bytes(b"x" * 32768)

    def fake_run(cmd, capture_output, text, **kwargs):
        class Result:
            returncode = 0
            if cmd[0] == "ffprobe":
                stderr = ""
                stdout = json.dumps({
                    "format": {"duration": "5.0", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
                    "streams": [
                        {
                            "codec_type": "video",
                            "codec_name": "h264",
                            "width": 1920,
                            "height": 1080,
                            "avg_frame_rate": "30/1",
                            "pix_fmt": "yuv420p",
                        },
                        {"codec_type": "audio", "codec_name": "aac"},
                    ],
                })
            else:
                stdout = ""
                stderr = "mean_volume: -20.0 dB\nmax_volume: -3.0 dB\n"
        return Result()

    monkeypatch.setattr("obify.core.quality.subprocess.run", fake_run)
    report = inspect_output(out, _scene_list())
    report = type(report)(
        output_path=report.output_path,
        checks=report.checks,
        expected_duration_sec=report.expected_duration_sec,
        actual_duration_sec=report.actual_duration_sec,
        production={"plan_hash": "sha256:plan", "render_run_id": "render-test"},
    )
    report_path = write_quality_report(report, default_quality_report_path(tmp_path))

    data = json.loads(report_path.read_text(encoding="utf-8"))
    assert data["ok"] is True
    assert data["checks"]
    assert data["creative"] is None
    assert data["production"]["plan_hash"] == "sha256:plan"
    assert data["production"]["render_run_id"] == "render-test"


def test_inspect_output_adds_creative_publish_ready_feedback(monkeypatch, tmp_path: Path):
    out = tmp_path / "out.mp4"
    out.write_bytes(b"x" * 32768)

    def fake_run(cmd, capture_output, text, **kwargs):
        class Result:
            returncode = 0
            if cmd[0] == "ffprobe":
                stderr = ""
                stdout = json.dumps({
                    "format": {
                        "duration": "5.0",
                        "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
                        "bit_rate": "6000000",
                    },
                    "streams": [
                        {
                            "codec_type": "video",
                            "codec_name": "h264",
                            "width": 1920,
                            "height": 1080,
                            "avg_frame_rate": "30/1",
                            "pix_fmt": "yuv420p",
                            "duration": "5.0",
                            "bit_rate": "6000000",
                        },
                        {"codec_type": "audio", "codec_name": "aac", "duration": "5.0"},
                    ],
                })
            else:
                stdout = ""
                stderr = "mean_volume: -20.0 dB\nmax_volume: -3.0 dB\n"
        return Result()

    monkeypatch.setattr("obify.core.quality.subprocess.run", fake_run)

    report = inspect_output(out, _scene_list())

    assert report.creative is not None
    assert report.creative["review_level"] == "publish_ready"
    assert report.creative["score"] == 100
    assert report.creative["suggestions"][0]["title"] == "Watch the contact sheet and final render"


def test_inspect_output_adds_creative_fix_suggestion_for_clipped_audio(
    monkeypatch,
    tmp_path: Path,
):
    out = tmp_path / "out.mp4"
    out.write_bytes(b"x" * 32768)

    def fake_run(cmd, capture_output, text, **kwargs):
        class Result:
            returncode = 0
            if cmd[0] == "ffprobe":
                stderr = ""
                stdout = json.dumps({
                    "format": {"duration": "5.0", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
                    "streams": [
                        {
                            "codec_type": "video",
                            "codec_name": "h264",
                            "width": 1920,
                            "height": 1080,
                            "avg_frame_rate": "30/1",
                            "pix_fmt": "yuv420p",
                        },
                        {"codec_type": "audio", "codec_name": "aac"},
                    ],
                })
            else:
                stdout = ""
                stderr = "mean_volume: -12.0 dB\nmax_volume: 0.0 dB\n"
        return Result()

    monkeypatch.setattr("obify.core.quality.subprocess.run", fake_run)

    report = inspect_output(out, _scene_list())

    assert report.creative is not None
    assert report.creative["review_level"] == "fix_before_publish"
    assert report.creative["suggestions"][0]["title"] == "Audio is clipping or too hot"
    assert report.creative["suggestions"][0]["priority"] == "high"


def test_create_quality_preview_artifacts_writes_scene_frames(monkeypatch, tmp_path: Path):
    out = tmp_path / "out.mp4"
    out.write_bytes(b"x" * 32768)
    commands = []

    def fake_run(cmd, capture_output, text, timeout):
        commands.append(cmd)
        Path(cmd[-1]).write_bytes(b"jpg")

        class Result:
            returncode = 0
            stderr = ""
            stdout = ""

        return Result()

    monkeypatch.setattr("obify.core.quality.subprocess.run", fake_run)

    artifacts = create_quality_preview_artifacts(
        out,
        _scene_list(),
        default_quality_preview_dir(tmp_path),
    )

    assert artifacts["errors"] == []
    assert len(artifacts["frames"]) == 1
    assert artifacts["frames"][0]["scene_id"] == "s0"
    assert artifacts["frames"][0]["timestamp_sec"] == 2.5
    assert Path(artifacts["frames"][0]["path"]).exists()
    assert Path(artifacts["contact_sheet"]).exists()
    assert len(commands) == 2


def test_cue_alignment_state_counts_scene_anchored_cues():
    scene_list = _scene_list()
    scene_list = SceneList(
        title=scene_list.title,
        slug=scene_list.slug,
        output=scene_list.output,
        scenes=scene_list.scenes,
        audio=AudioSettings(
            music=[
                MusicSettings(
                    path=Path("/abs/cue.mp3"),
                    volume_db=-12,
                    start_scene_id="s0",
                    end_scene_id="s0",
                    timing_source="measured_voiceover",
                    start_sec=0.0,
                    duration_sec=5.0,
                )
            ],
            sound_effects=[
                SoundEffectSettings(
                    path=Path("/abs/hit.mp3"),
                    volume_db=-10,
                    start_clip_id="s0-clip-01",
                    end_clip_id="s0-clip-01",
                    timing_source="measured_visual_clip",
                    start_sec=0.0,
                    duration_sec=5.0,
                )
            ],
        ),
        intro=scene_list.intro,
        outro=scene_list.outro,
    )

    state = cue_alignment_state(scene_list)

    assert state["anchored_music_cues"] == 1
    assert state["anchored_sfx_cues"] == 1
    assert state["anchored_total"] == 2
    assert state["timing_locked"] is True


def test_inspect_output_checks_scene_anchored_music_alignment(monkeypatch, tmp_path: Path):
    out = tmp_path / "out.mp4"
    out.write_bytes(b"x" * 32768)
    scene_list = _scene_list()
    scene_list = SceneList(
        title=scene_list.title,
        slug=scene_list.slug,
        output=scene_list.output,
        scenes=scene_list.scenes,
        audio=AudioSettings(
            music=[
                MusicSettings(
                    path=Path("/abs/cue.mp3"),
                    volume_db=-12,
                    start_scene_id="s0",
                    end_scene_id="s0",
                    timing_source="measured_voiceover",
                    start_sec=1.0,
                    duration_sec=4.0,
                )
            ]
        ),
        intro=scene_list.intro,
        outro=scene_list.outro,
    )

    def fake_run(cmd, capture_output, text, **kwargs):
        class Result:
            returncode = 0
            if cmd[0] == "ffprobe":
                stderr = ""
                stdout = json.dumps({
                    "format": {"duration": "5.0", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
                    "streams": [
                        {
                            "codec_type": "video",
                            "codec_name": "h264",
                            "width": 1920,
                            "height": 1080,
                            "avg_frame_rate": "30/1",
                            "pix_fmt": "yuv420p",
                        },
                        {"codec_type": "audio", "codec_name": "aac"},
                    ],
                })
            else:
                stdout = ""
                stderr = "mean_volume: -20.0 dB\nmax_volume: -3.0 dB\n"
        return Result()

    monkeypatch.setattr("obify.core.quality.subprocess.run", fake_run)
    report = inspect_output(out, scene_list)
    assert not report.ok
    assert "music_cue_alignment_01" in [failure.name for failure in report.failures()]


def test_inspect_output_checks_scene_anchored_sfx_alignment(monkeypatch, tmp_path: Path):
    out = tmp_path / "out.mp4"
    out.write_bytes(b"x" * 32768)
    scene_list = _scene_list()
    scene_list = SceneList(
        title=scene_list.title,
        slug=scene_list.slug,
        output=scene_list.output,
        scenes=scene_list.scenes,
        audio=AudioSettings(
            sound_effects=[
                SoundEffectSettings(
                    path=Path("/abs/hit.mp3"),
                    volume_db=-10,
                    start_clip_id="s0-clip-01",
                    end_clip_id="s0-clip-01",
                    timing_source="measured_visual_clip",
                    start_sec=0.0,
                    duration_sec=5.0,
                )
            ]
        ),
        intro=scene_list.intro,
        outro=scene_list.outro,
    )

    def fake_run(cmd, capture_output, text, **kwargs):
        class Result:
            returncode = 0
            if cmd[0] == "ffprobe":
                stderr = ""
                stdout = json.dumps({
                    "format": {"duration": "5.0", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
                    "streams": [
                        {
                            "codec_type": "video",
                            "codec_name": "h264",
                            "width": 1920,
                            "height": 1080,
                            "avg_frame_rate": "30/1",
                            "pix_fmt": "yuv420p",
                        },
                        {"codec_type": "audio", "codec_name": "aac"},
                    ],
                })
            else:
                stdout = ""
                stderr = "mean_volume: -20.0 dB\nmax_volume: -3.0 dB\n"
        return Result()

    monkeypatch.setattr("obify.core.quality.subprocess.run", fake_run)
    report = inspect_output(out, scene_list)
    assert report.ok
    assert "sfx_cue_alignment_01" == next(check.name for check in report.checks if check.name == "sfx_cue_alignment_01")


def test_inspect_output_clamps_final_scene_ambience_tail(monkeypatch, tmp_path: Path):
    out = tmp_path / "out.mp4"
    out.write_bytes(b"x" * 32768)
    scene_a = Scene(
        id="scene_a",
        start_sec=0.0,
        duration_sec=4.0,
        voiceover_path=Path("/abs/a.mp3"),
        visuals=[VisualClip(visual=StillVisual(path=Path("/abs/a.png")), duration_sec=4.0)],
        transition_in=None,
    )
    scene_b = Scene(
        id="scene_b",
        start_sec=4.0,
        duration_sec=6.0,
        voiceover_path=Path("/abs/b.mp3"),
        visuals=[VisualClip(visual=StillVisual(path=Path("/abs/b.png")), duration_sec=6.0)],
        transition_in=None,
    )
    scene_list = SceneList(
        title="T",
        slug="t",
        output=OutputSettings(width=1920, height=1080, framerate=30, codec="h264"),
        scenes=[scene_a, scene_b],
        audio=AudioSettings(
            ambience=[
                AmbienceSettings(
                    path=Path("/abs/ambience.mp3"),
                    start_scene_id="scene_b",
                    end_scene_id="scene_b",
                    timing_source="measured_voiceover",
                    start_sec=3.4,
                    duration_sec=6.6,
                    starts_before_scene_sec=0.6,
                    ends_after_scene_sec=0.8,
                )
            ]
        ),
        intro=None,
        outro=None,
    )

    def fake_run(cmd, capture_output, text, **kwargs):
        class Result:
            returncode = 0
            if cmd[0] == "ffprobe":
                stderr = ""
                stdout = json.dumps({
                    "format": {"duration": "10.0", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
                    "streams": [
                        {
                            "codec_type": "video",
                            "codec_name": "h264",
                            "width": 1920,
                            "height": 1080,
                            "avg_frame_rate": "30/1",
                            "pix_fmt": "yuv420p",
                        },
                        {"codec_type": "audio", "codec_name": "aac"},
                    ],
                })
            else:
                stdout = ""
                stderr = "mean_volume: -20.0 dB\nmax_volume: -3.0 dB\n"
        return Result()

    monkeypatch.setattr("obify.core.quality.subprocess.run", fake_run)
    report = inspect_output(out, scene_list)

    assert report.ok
    assert "ambience_cue_alignment_01" == next(
        check.name for check in report.checks if check.name == "ambience_cue_alignment_01"
    )
