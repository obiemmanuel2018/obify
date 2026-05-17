from pathlib import Path

import pytest
import yaml

from obify.generation import JobStatus
from obify.generation.providers import fake_provider_registry
from obify.generation.stills import build_stills
from obify.generation.stills.validation import StillValidationError


def _write_stills_manifest(video_dir: Path, *, prompt: str | None = "Premium sneaker") -> None:
    (video_dir / "assets" / "stills").mkdir(parents=True)
    still_generation = {"provider": "fake", "prompt": prompt}
    if prompt is None:
        del still_generation["prompt"]
    (video_dir / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Stills",
                "slug": "stills",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "scene-01",
                        "still": {
                            "type": "generated",
                            "output": "assets/stills/scene-01.png",
                            "generation": still_generation,
                        },
                        "voiceover": "assets/voiceover/scene-01.mp3",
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


def test_build_stills_dry_run_only_plans_still_jobs(tmp_path: Path):
    _write_stills_manifest(tmp_path)

    result = build_stills(tmp_path, dry_run=True)

    assert len(result.plan.jobs) == 1
    assert result.run.results[0].status == JobStatus.PENDING
    assert not (tmp_path / "cache" / "generation").exists()


def test_build_stills_with_fake_provider_writes_output(tmp_path: Path):
    _write_stills_manifest(tmp_path)

    result = build_stills(
        tmp_path,
        providers=fake_provider_registry(),
        provider_override="fake",
    )

    assert result.run.ok
    assert result.run.results[0].status == JobStatus.SUCCEEDED
    output = tmp_path / "assets" / "stills" / "scene-01.png"
    assert output.exists()
    assert output.stat().st_size > 0


def test_build_stills_rejects_missing_prompt(tmp_path: Path):
    _write_stills_manifest(tmp_path, prompt=None)

    with pytest.raises(StillValidationError, match="generation.prompt"):
        build_stills(
            tmp_path,
            providers=fake_provider_registry(),
            provider_override="fake",
        )
