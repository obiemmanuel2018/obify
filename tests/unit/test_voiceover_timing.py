from __future__ import annotations

import json
from pathlib import Path

import yaml

from obify.generation.motion import build_motion
from obify.generation.providers import ProviderRegistry, fake_provider_registry
from obify.generation.timing import (
    VoiceoverTimingEntry,
    load_voiceover_timing_cache,
    load_voiceover_sidecar_alignment,
    transcription_from_elevenlabs_forced_alignment,
    transcription_from_elevenlabs_alignment,
    write_voiceover_alignment_cache,
    VoiceoverAlignmentEntry,
    write_voiceover_timing_cache,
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


def test_scoped_voiceover_timing_cache_merge_preserves_other_scenes(tmp_path: Path):
    video = tmp_path / "video"
    write_voiceover_timing_cache(
        video,
        [VoiceoverTimingEntry("scene-01", "assets/voiceover/scene-01.mp3", 4.0)],
    )

    write_voiceover_timing_cache(
        video,
        [VoiceoverTimingEntry("scene-02", "assets/voiceover/scene-02.mp3", 5.0)],
        merge_existing=True,
    )

    assert load_voiceover_timing_cache(video) == {"scene-01": 4.0, "scene-02": 5.0}


def test_voiceover_generation_aligns_existing_audio_without_sidecar(tmp_path: Path, monkeypatch):
    video = tmp_path / "video"
    _write_manifest(video)
    output = video / "assets" / "voiceover" / "scene-01.mp3"
    output.write_bytes(b"existing-audio")
    monkeypatch.setattr(
        "obify.generation.voiceover.builder.probe_media_duration_sec",
        lambda path: 4.25,
    )
    monkeypatch.setattr(
        "obify.generation.voiceover.builder.inspect_generated_output",
        lambda job: None,
    )

    class AligningProvider:
        def align_voiceover(self, job):
            return {
                "words": [
                    {"text": "Hello.", "start": 0.0, "end": 1.0, "loss": 0.01},
                ],
                "loss": 0.01,
            }

    providers = ProviderRegistry()
    providers.register_voice("fake", AligningProvider())

    result = build_voiceovers(video, providers=providers)

    assert result.run.ok
    cache = yaml.safe_load(
        (video / "cache" / "timing" / "voiceover_alignment.json").read_text(
            encoding="utf-8"
        )
    )
    assert cache["voiceovers"][0]["scene_id"] == "scene-01"
    assert cache["voiceovers"][0]["words"][0]["text"] == "Hello."


def test_motion_build_uses_measured_visual_clip_duration(tmp_path: Path, monkeypatch):
    video = tmp_path / "video"
    _write_manifest(video)
    monkeypatch.setattr("obify.generation.timing.probe_media_duration_sec", lambda path: 9.5)

    voiceover_result = build_voiceovers(video, providers=fake_provider_registry())
    assert voiceover_result.run.ok

    motion_result = build_motion(video, providers=fake_provider_registry())

    assert motion_result.run.ok
    motion_job = motion_result.plan.jobs[0]
    assert motion_job.params["clip_id"] == "scene-01_clip_01"
    assert motion_job.params["timing_source"] == "measured_visual_clip"
    motion_bytes = (video / "assets" / "motion" / "scene-01.mp4").read_bytes()
    assert b'"duration_sec": 9.5' in motion_bytes


def test_motion_build_uses_anchored_visual_clip_window(tmp_path: Path, monkeypatch):
    video = tmp_path / "video"
    (video / "assets" / "voiceover").mkdir(parents=True, exist_ok=True)
    (video / "assets" / "stills").mkdir(parents=True, exist_ok=True)
    (video / "assets" / "motion").mkdir(parents=True, exist_ok=True)
    (video / "assets" / "voiceover" / "scene-01.mp3").write_bytes(b"voice")
    (video / "assets" / "stills" / "scene-01.png").write_bytes(b"still")
    (video / "manifest.yaml").write_text(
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
                            "generation": {"provider": "fake", "text": "Hello world."},
                        },
                        "visuals": [
                            {
                                "id": "scene-01-clip-01",
                                "type": "still",
                                "path": "assets/stills/scene-01.png",
                                "anchor": "Hello",
                            },
                            {
                                "id": "scene-01-clip-02",
                                "type": "generated_motion",
                                "source": "assets/stills/scene-01.png",
                                "output": "assets/motion/scene-01.mp4",
                                "anchor": "world",
                                "generation": {"provider": "fake", "prompt": "slow push"},
                            },
                        ],
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    write_voiceover_alignment_cache(
        video,
        [
            VoiceoverAlignmentEntry(
                scene_id="scene-01",
                voiceover="assets/voiceover/scene-01.mp3",
                duration_sec=8.0,
                words=(
                    Word(start=0.0, end=1.0, text="Hello"),
                    Word(start=3.0, end=4.0, text="world."),
                ),
            )
        ],
    )
    monkeypatch.setattr("obify.generation.timing.probe_media_duration_sec", lambda path: 8.0)

    motion_result = build_motion(video, providers=fake_provider_registry())

    assert motion_result.run.ok
    motion_job = motion_result.plan.jobs[0]
    assert motion_job.params["clip_id"] == "scene-01-clip-02"
    assert motion_job.params["start_sec"] == 3.0
    assert motion_job.params["duration_sec"] == 5.0
    assert motion_job.params["timing_source"] == "measured_visual_clip"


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


def test_elevenlabs_forced_alignment_converts_to_words():
    transcription = transcription_from_elevenlabs_forced_alignment(
        {
            "words": [
                {"text": "Hello", "start": 0, "end": 0.4, "loss": 0.01},
                {"text": "world.", "start": 0.5, "end": 1.0, "loss": 0.02},
            ],
            "loss": 0.015,
        }
    )

    assert transcription is not None
    assert [(word.text, word.start, word.end) for word in transcription.words] == [
        ("Hello", 0.0, 0.4),
        ("world.", 0.5, 1.0),
    ]


def test_sidecar_prefers_forced_alignment_words(tmp_path: Path):
    voiceover = tmp_path / "scene.mp3"
    voiceover.write_bytes(b"audio")
    (tmp_path / "scene.mp3.alignment.json").write_text(
        json.dumps(
            {
                "forced_alignment": {
                    "words": [{"text": "Forced", "start": 0.0, "end": 1.0}],
                },
                "alignment": {
                    "characters": list("Old"),
                    "character_start_times_seconds": [0.0, 0.1, 0.2],
                    "character_end_times_seconds": [0.1, 0.2, 0.3],
                },
            }
        ),
        encoding="utf-8",
    )

    transcription = load_voiceover_sidecar_alignment(voiceover)

    assert transcription is not None
    assert [word.text for word in transcription.words] == ["Forced"]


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
