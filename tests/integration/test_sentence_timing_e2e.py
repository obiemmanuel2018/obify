"""End-to-end: a manifest with implicit visual durations -> assembled SceneList."""
import shutil
import subprocess
from unittest.mock import patch

import pytest

from obify.core.assembler import assemble
from obify.core.transcription import Transcription, Word


@pytest.fixture
def sentences_video(tmp_path):
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg required to generate fixture audio")
    video = tmp_path / "sentences-test"
    vo_dir = video / "assets" / "voiceover"
    stills_dir = video / "assets" / "stills"
    vo_dir.mkdir(parents=True)
    stills_dir.mkdir(parents=True)
    subprocess.run([
        "ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=10",
        "-c:a", "libmp3lame", "-q:a", "9", str(vo_dir / "scene-01.mp3"),
    ], check=True, capture_output=True)
    for name in ("a.png", "b.png", "c.png"):
        subprocess.run([
            "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=red:s=320x240",
            "-frames:v", "1", str(stills_dir / name),
        ], check=True, capture_output=True)
    (video / "manifest.yaml").write_text("""
version: 1
title: sentences test
slug: sentences-test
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
      - type: still
        path: assets/stills/b.png
      - type: still
        path: assets/stills/c.png
""", encoding="utf-8")
    return video


def test_inferred_visual_timing_distributes_across_sentences(sentences_video):
    """Sentence boundaries from a fake transcription drive 3-clip distribution."""
    fake_transcription = Transcription(words=[
        Word(start=0.0, end=1.0, text="First"),
        Word(start=1.0, end=2.0, text="sentence."),
        Word(start=2.0, end=4.0, text="Second"),
        Word(start=4.0, end=5.0, text="sentence."),
        Word(start=5.0, end=8.0, text="Third"),
        Word(start=8.0, end=9.0, text="sentence."),
    ])
    with patch("obify.core.assembler.transcribe", return_value=fake_transcription), \
         patch("obify.core.assembler.probe_duration_sec", return_value=10.0):
        scene_list = assemble(sentences_video / "manifest.yaml")

    scene = scene_list.scenes[0]
    assert len(scene.visuals) == 3
    # Sentence boundaries at 2.0, 5.0, 9.0 -> segment durations 2.0, 3.0, 5.0 (last extended to VO end)
    assert scene.visuals[0].duration_sec == pytest.approx(2.0)
    assert scene.visuals[1].duration_sec == pytest.approx(3.0)
    assert scene.visuals[2].duration_sec == pytest.approx(5.0)
    # Total duration must equal the voiceover length
    total = sum(v.duration_sec for v in scene.visuals)
    assert total == pytest.approx(10.0)
