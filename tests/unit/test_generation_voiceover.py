from pathlib import Path

import pytest
import yaml

from obify.generation import JobStatus
from obify.generation.providers import fake_provider_registry
from obify.generation.voiceover import build_voiceovers
from obify.generation.voiceover.validation import VoiceoverValidationError


def _write_voiceover_manifest(video_dir: Path, *, text: str | None = "Hello world.") -> None:
    (video_dir / "assets" / "voiceover").mkdir(parents=True)
    voice_generation = {"provider": "fake", "text": text}
    if text is None:
        del voice_generation["text"]
    (video_dir / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Voiceover",
                "slug": "voiceover",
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
                            "generation": voice_generation,
                        },
                        "visual": {
                            "type": "still",
                            "path": "assets/stills/scene-01.png",
                        },
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )


def test_build_voiceovers_dry_run_only_plans_voiceover_jobs(tmp_path: Path):
    _write_voiceover_manifest(tmp_path)

    result = build_voiceovers(tmp_path, dry_run=True)

    assert len(result.plan.jobs) == 1
    assert result.run.results[0].status == JobStatus.PENDING
    assert not (tmp_path / "cache" / "generation").exists()


def test_build_voiceovers_with_fake_provider_writes_output(tmp_path: Path):
    _write_voiceover_manifest(tmp_path)

    result = build_voiceovers(
        tmp_path,
        providers=fake_provider_registry(),
        provider_override="fake",
    )

    assert result.run.ok
    assert result.run.results[0].status == JobStatus.SUCCEEDED
    output = tmp_path / "assets" / "voiceover" / "scene-01.mp3"
    assert output.exists()
    assert output.stat().st_size > 0


def test_build_voiceovers_rejects_missing_text(tmp_path: Path):
    _write_voiceover_manifest(tmp_path, text=None)

    with pytest.raises(VoiceoverValidationError, match="generation.text"):
        build_voiceovers(
            tmp_path,
            providers=fake_provider_registry(),
            provider_override="fake",
        )
