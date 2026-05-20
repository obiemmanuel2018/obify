from __future__ import annotations

from pathlib import Path

import yaml

from obify.generation.motion import build_motion
from obify.generation.providers import fake_provider_registry
from obify.generation.voiceover import build_voiceovers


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
