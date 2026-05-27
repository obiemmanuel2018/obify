import json
from pathlib import Path

from obify.core.models import (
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
    cue_alignment_state,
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
            else:
                stdout = ""
                stderr = (
                    "black_start:1 black_end:2.2 black_duration:1.2\n"
                    "mean_volume: -20.0 dB\nmax_volume: -3.0 dB\n"
                )
        return Result()

    monkeypatch.setattr("obify.core.quality.subprocess.run", fake_run)
    report = inspect_output(out, _scene_list())
    assert report.ok
    black_check = next(check for check in report.checks if check.name == "black_frames")
    assert not black_check.ok
    assert black_check.severity == "warning"
    assert black_check.detail == "1.00-2.20s (1.20s)"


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
    assert data["production"]["plan_hash"] == "sha256:plan"
    assert data["production"]["render_run_id"] == "render-test"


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
