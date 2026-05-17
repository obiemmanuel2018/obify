from pathlib import Path

import yaml

from obify.generation import AssetType, JobStatus, estimate_plan_cost, plan_generation
from obify.generation.cache import (
    generation_input_hash,
    load_cached_result,
    request_path,
    result_path,
)
from obify.generation.providers import fake_provider_registry
from obify.generation.runner import run_generation_plan


def _write_generated_manifest(video_dir: Path) -> None:
    (video_dir / "assets" / "stills").mkdir(parents=True)
    (video_dir / "assets" / "motion").mkdir(parents=True)
    (video_dir / "assets" / "voiceover").mkdir(parents=True)
    (video_dir / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Generated Video",
                "slug": "generated-video",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "generation": {
                    "defaults": {
                        "stills": {"provider": "fal", "model": "flux-pro"},
                        "motion": {
                            "provider": "fal",
                            "model": "wan-2.7-i2v",
                            "duration_sec": 5,
                            "resolution": "720p",
                        },
                        "voiceover": {"provider": "elevenlabs", "voice": "warm_male"},
                    }
                },
                "scenes": [
                    {
                        "id": "scene-01",
                        "still": {
                            "type": "generated",
                            "output": "assets/stills/scene-01.png",
                            "generation": {"prompt": "premium sneaker"},
                        },
                        "voiceover": {
                            "type": "generated",
                            "output": "assets/voiceover/scene-01.mp3",
                            "generation": {"text": "Meet the sneaker."},
                        },
                        "visual": {
                            "type": "generated_motion",
                            "source": "assets/stills/scene-01.png",
                            "output": "assets/motion/scene-01.mp4",
                            "generation": {"preset": "slow_product_push"},
                        },
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )


def test_plan_generation_detects_generated_assets(tmp_path: Path):
    _write_generated_manifest(tmp_path)

    plan = plan_generation(tmp_path)

    assert [job.asset_type for job in plan.jobs] == [
        AssetType.STILL,
        AssetType.VOICEOVER,
        AssetType.MOTION,
    ]
    assert all(job.status == JobStatus.PENDING for job in plan.jobs)
    motion = plan.jobs_for(AssetType.MOTION)[0]
    assert motion.provider == "fal"
    assert motion.model == "wan-2.7-i2v"
    assert motion.params["duration_sec"] == 5
    assert motion.params["resolution"] == "720p"


def test_plan_generation_skips_existing_outputs(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    (tmp_path / "assets" / "stills" / "scene-01.png").write_bytes(b"image")

    plan = plan_generation(tmp_path)

    still = plan.jobs_for(AssetType.STILL)[0]
    assert still.status == JobStatus.SKIPPED
    assert still.reason == "output already exists"


def test_estimate_plan_cost_counts_only_pending_jobs(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    (tmp_path / "assets" / "voiceover" / "scene-01.mp3").write_bytes(b"audio")

    estimate = estimate_plan_cost(plan_generation(tmp_path))

    assert estimate.total_usd == 0.55


def test_generation_input_hash_changes_when_source_changes(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    source = tmp_path / "assets" / "stills" / "scene-01.png"
    source.write_bytes(b"first")
    motion = plan_generation(tmp_path).jobs_for(AssetType.MOTION)[0]

    first_hash = generation_input_hash(motion, video_dir=tmp_path)
    source.write_bytes(b"second")
    second_hash = generation_input_hash(motion, video_dir=tmp_path)

    assert first_hash != second_hash


def test_run_generation_plan_dry_run_does_not_write_cache(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    plan = plan_generation(tmp_path)

    result = run_generation_plan(plan, dry_run=True)

    assert result.ok
    assert all(item.status == JobStatus.PENDING for item in result.results)
    assert not (tmp_path / "cache" / "generation").exists()


def test_run_generation_plan_writes_request_and_result_metadata(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    plan = plan_generation(tmp_path)

    result = run_generation_plan(plan)

    assert result.ok
    for job_result in result.results:
        assert request_path(tmp_path, job_result.job).exists()
        cached = load_cached_result(result_path(tmp_path, job_result.job))
        assert cached is not None
        assert cached.input_hash == job_result.input_hash
        assert cached.status == JobStatus.PENDING.value


def test_run_generation_plan_skips_existing_outputs_without_force(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    output = tmp_path / "assets" / "motion" / "scene-01.mp4"
    output.write_bytes(b"video")
    plan = plan_generation(tmp_path)

    result = run_generation_plan(plan)

    motion = [
        item for item in result.results if item.job.asset_type == AssetType.MOTION
    ][0]
    assert motion.status == JobStatus.SKIPPED


def test_run_generation_plan_force_marks_existing_output_pending(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    output = tmp_path / "assets" / "motion" / "scene-01.mp4"
    output.write_bytes(b"video")
    plan = plan_generation(tmp_path, include_existing=False)

    result = run_generation_plan(plan, force=True)

    motion = [
        item for item in result.results if item.job.asset_type == AssetType.MOTION
    ][0]
    assert motion.status == JobStatus.PENDING


def test_run_generation_plan_executes_fake_provider(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    (tmp_path / "assets" / "stills" / "scene-01.png").write_bytes(b"source")
    plan = plan_generation(tmp_path, include_existing=False)

    result = run_generation_plan(
        plan,
        force=True,
        providers=fake_provider_registry(),
        provider_override="fake",
    )

    assert result.ok
    assert all(item.status == JobStatus.SUCCEEDED for item in result.results)
    for job in plan.jobs:
        assert job.output_path.exists()
        cached = load_cached_result(result_path(tmp_path, job))
        assert cached is not None
        assert cached.status == JobStatus.SUCCEEDED.value
        assert cached.provider_job_id is not None


def test_run_generation_plan_records_provider_failure(tmp_path: Path):
    _write_generated_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.yaml"
    data = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    del data["scenes"][0]["still"]
    manifest_path.write_text(yaml.safe_dump(data), encoding="utf-8")
    plan = plan_generation(tmp_path, include_existing=False)

    result = run_generation_plan(
        plan,
        providers=fake_provider_registry(),
        provider_override="fake",
    )

    assert not result.ok
    motion = [
        item for item in result.results if item.job.asset_type == AssetType.MOTION
    ][0]
    assert motion.status == JobStatus.FAILED
    assert motion.error and "source image not found" in motion.error
