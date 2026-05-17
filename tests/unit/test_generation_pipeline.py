from pathlib import Path
import json

import pytest
import yaml

from obify.generation import AssetType, JobStatus, generate_all_assets
from obify.generation.errors import GenerationCostError
from obify.generation.providers import fake_provider_registry


def _write_pipeline_manifest(video_dir: Path) -> None:
    (video_dir / "assets" / "stills").mkdir(parents=True)
    (video_dir / "assets" / "motion").mkdir(parents=True)
    (video_dir / "assets" / "voiceover").mkdir(parents=True)
    (video_dir / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Pipeline",
                "slug": "pipeline",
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
                            "generation": {
                                "provider": "fake",
                                "prompt": "Premium sneaker",
                            },
                        },
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/scene-01.mp3",
                            "generation": {
                                "provider": "fake",
                                "text": "Meet the sneaker.",
                            },
                        },
                        "visual": {
                            "type": "generated_motion",
                            "source": "assets/stills/scene-01.png",
                            "output": "assets/motion/scene-01.mp4",
                            "generation": {
                                "provider": "fake",
                                "preset": "slow_product_push",
                            },
                        },
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )


def test_generate_all_assets_runs_dependency_order(tmp_path: Path):
    _write_pipeline_manifest(tmp_path)

    result = generate_all_assets(
        tmp_path,
        providers=fake_provider_registry(),
        provider_override="fake",
    )

    assert result.ok
    assert [stage.name for stage in result.stages] == ["voiceover", "stills", "motion"]
    assert all(item.status == JobStatus.SUCCEEDED for item in result.results)
    assert (tmp_path / "assets" / "voiceover" / "scene-01.mp3").exists()
    assert (tmp_path / "assets" / "stills" / "scene-01.png").exists()
    assert (tmp_path / "assets" / "motion" / "scene-01.mp4").exists()
    summary = json.loads(
        (tmp_path / "cache" / "generation" / "summary.json").read_text(encoding="utf-8")
    )
    assert summary["ok"] is True
    assert summary["total_jobs"] == 3
    assert summary["counts"]["succeeded"] == 3


def test_generate_all_assets_dry_run_does_not_validate_missing_motion_source(tmp_path: Path):
    _write_pipeline_manifest(tmp_path)

    result = generate_all_assets(tmp_path, dry_run=True)

    assert result.ok
    assert [item.job.asset_type for item in result.results] == [
        AssetType.VOICEOVER,
        AssetType.STILL,
        AssetType.MOTION,
    ]
    assert not (tmp_path / "cache" / "generation").exists()


def test_generate_all_assets_respects_max_cost(tmp_path: Path):
    _write_pipeline_manifest(tmp_path)

    with pytest.raises(GenerationCostError, match="exceeds limit"):
        generate_all_assets(
            tmp_path,
            providers=fake_provider_registry(),
            provider_override="fake",
            max_cost_usd=0.01,
        )

    assert not (tmp_path / "assets" / "motion" / "scene-01.mp4").exists()
