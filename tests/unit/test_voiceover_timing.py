from __future__ import annotations

from pathlib import Path

import yaml

from obify.generation.motion import build_motion
from obify.generation.providers import fake_provider_registry
from obify.generation.timing import (
    transcription_from_elevenlabs_alignment,
    write_voiceover_alignment_cache,
    VoiceoverAlignmentEntry,
)
from obify.generation.voiceover import build_voiceovers
from obify.core.transcription import Word


def _write_manifest(base: Path) -> None:
    (base / "assets" / "voiceover").mkdir(parents=True, exist_ok=True)
    (base / "assets" / "stills").mkdir(parents=True, exist_ok=True)
    (base / "assets" / "motion").mkdir(parents=True, exist_ok=True)
    (base / "assets" / "stills" / "scene-01.png").write_bytes(b"still")
    (base / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "video",
                "slug": "video",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "scene-01",
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/scene-01.mp3",
                            "generation": {"provider": "fake", "text": "Hello."},
                        },
                        "visual": {
                            "type": "generated_motion",
                            "source": "assets/stills/scene-01.png",
                            "output": "assets/motion/scene-01.mp4",
                            "generation": {"provider": "fake", "preset": "slow_product_push"},
                        },
                    },
                ],
            }
        ),
        encoding="utf-8",
    )


def test_voiceover_generation_writes_timing_cache(tmp_path: Path, monkeypatch):
    video = tmp_path / "video"
    _write_manifest(video)
    monkeypatch.setattr(
        "obify.generation.voiceover.builder.probe_media_duration_sec",
        lambda path: 4.25,
    )

    result = build_voiceovers(video, providers=fake_provider_registry())

    assert result.run.ok
    cache = yaml.safe_load((video / "cache" / "timing" / "voiceover.json").read_text(encoding="utf-8"))
    assert cache["voiceovers"][0]["scene_id"] == "scene-01"
    assert cache["voiceovers"][0]["duration_sec"] == 4.25


def test_motion_build_uses_measured_voiceover_duration(tmp_path: Path, monkeypatch):
    video = tmp_path / "video"
    _write_manifest(video)
    monkeypatch.setattr("obify.generation.timing.probe_media_duration_sec", lambda path: 9.5)

    voiceover_result = build_voiceovers(video, providers=fake_provider_registry())
    assert voiceover_result.run.ok

    motion_result = build_motion(video, providers=fake_provider_registry())

    assert motion_result.run.ok
    motion_bytes = (video / "assets" / "motion" / "scene-01.mp4").read_bytes()
    assert b'"duration_sec": 9.5' in motion_bytes


def test_elevenlabs_alignment_converts_to_words_without_audio_tags():
    transcription = transcription_from_elevenlabs_alignment(
        {
            "characters": list("[thoughtful]Hello world."),
            "character_start_times_seconds": [index / 10 for index in range(24)],
            "character_end_times_seconds": [(index + 1) / 10 for index in range(24)],
        }
    )

    assert transcription is not None
    assert [word.text for word in transcription.words] == ["Hello", "world."]


def test_alignment_cache_is_written(tmp_path: Path):
    video = tmp_path / "video"
    write_voiceover_alignment_cache(
        video,
        [
            VoiceoverAlignmentEntry(
                scene_id="scene-01",
                voiceover="assets/voiceover/scene-01.mp3",
                duration_sec=2.0,
                words=(Word(start=0.0, end=1.0, text="Hello."),),
            )
        ],
    )

    assert (video / "cache" / "timing" / "voiceover_alignment.json").exists()
