import json
from pathlib import Path

from obify.core.models import AudioSettings, OutputSettings, Scene, SceneList, StillVisual, VisualClip
from obify.core.quality import inspect_output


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
    out.write_bytes(b"x" * 2048)

    def fake_run(cmd, capture_output, text, **kwargs):
        class Result:
            returncode = 0
            if cmd[0] == "ffprobe":
                stderr = ""
                stdout = json.dumps({
                    "format": {"duration": "5.02"},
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
    out.write_bytes(b"x" * 2048)

    def fake_run(cmd, capture_output, text, **kwargs):
        class Result:
            returncode = 0
            if cmd[0] == "ffprobe":
                stderr = ""
                stdout = json.dumps({
                    "format": {"duration": "5.0"},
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
    out.write_bytes(b"x" * 2048)

    def fake_run(cmd, capture_output, text, **kwargs):
        class Result:
            returncode = 0
            if cmd[0] == "ffprobe":
                stderr = ""
                stdout = json.dumps({
                    "format": {"duration": "5.0"},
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
    assert black_check.detail == "1.00-2.20s (1.20s)"


def test_inspect_output_reports_clipped_audio(monkeypatch, tmp_path: Path):
    out = tmp_path / "out.mp4"
    out.write_bytes(b"x" * 2048)

    def fake_run(cmd, capture_output, text, **kwargs):
        class Result:
            returncode = 0
            if cmd[0] == "ffprobe":
                stderr = ""
                stdout = json.dumps({
                    "format": {"duration": "5.0"},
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
