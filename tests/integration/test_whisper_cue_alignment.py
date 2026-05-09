"""End-to-end test: cue-driven manifest → assembled SceneList with correct durations.

Doesn't actually call Whisper (mocked), but exercises everything from manifest
parsing through assembler with a realistic flow.
"""
import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from obify.core.assembler import assemble
from obify.core.transcription import Transcription, Word


@pytest.fixture
def cue_video(tmp_path):
    """A minimal video dir with a manifest using cue alignment."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg required to generate fixture audio")

    video = tmp_path / "cue-test"
    vo_dir = video / "assets" / "voiceover"
    stills_dir = video / "assets" / "stills"
    vo_dir.mkdir(parents=True)
    stills_dir.mkdir(parents=True)

    # Synthesize a tiny VO (10 s sine tone) so existence checks pass
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=10",
            "-c:a", "libmp3lame", "-q:a", "9",
            str(vo_dir / "scene-01.mp3"),
        ],
        check=True,
        capture_output=True,
    )
    # Two tiny stills
    for color, name in [("red", "a.png"), ("blue", "b.png")]:
        subprocess.run(
            [
                "ffmpeg", "-y",
                "-f", "lavfi", "-i", f"color=c={color}:s=320x240",
                "-frames:v", "1",
                str(stills_dir / name),
            ],
            check=True,
            capture_output=True,
        )

    manifest_text = """
version: 1
title: cue test
slug: cue-test
output:
  resolution: 1920x1080
  framerate: 30
  format: mp4
  codec: h264
scenes:
  - id: scene-01
    voiceover: assets/voiceover/scene-01.mp3
    visuals:
      - type: still
        path: assets/stills/a.png
        cue: "first"
      - type: still
        path: assets/stills/b.png
        cue: "second"
"""
    (video / "manifest.yaml").write_text(manifest_text, encoding="utf-8")
    return video


def test_assembler_resolves_cues_into_scene_durations(cue_video, monkeypatch):
    """The full manifest → assembler flow produces clip durations matching cue spacing."""
    fake_transcription = Transcription(words=[
        Word(start=0.0, end=0.5, text="first"),
        Word(start=4.0, end=4.5, text="second"),
    ])

    # Patch probe_duration_sec so we don't need ffprobe to parse the MP3,
    # and patch transcribe so we don't need Whisper installed.
    monkeypatch.setattr(
        "obify.core.assembler.probe_duration_sec",
        lambda p: 10.0,
    )
    monkeypatch.setattr(
        "obify.core.assembler.transcribe",
        lambda *a, **kw: fake_transcription,
    )

    scene_list = assemble(cue_video / "manifest.yaml")

    assert len(scene_list.scenes) == 1
    scene = scene_list.scenes[0]
    assert len(scene.visuals) == 2

    # First clip: cue at 0.0s, next anchor at 4.0s → duration 4.0s
    assert scene.visuals[0].duration_sec == pytest.approx(4.0)
    # Second clip: cue at 4.0s, scene ends at 10.0s → duration 6.0s
    assert scene.visuals[1].duration_sec == pytest.approx(6.0)

    # Cue strings are propagated to the domain model
    assert scene.visuals[0].cue == "first"
    assert scene.visuals[1].cue == "second"
