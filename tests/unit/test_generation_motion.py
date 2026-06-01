from pathlib import Path

import pytest
import yaml

from obify.generation import AssetType
from obify.generation.timing import VoiceoverTimingEntry, write_voiceover_timing_cache
from obify.generation import JobStatus
from obify.generation.motion import build_motion
from obify.generation.motion.validation import MotionValidationError
from obify.generation.providers import fake_provider_registry


def _write_motion_manifest(video_dir: Path) -> None:
    (video_dir / "assets" / "voiceover").mkdir(parents=True)
    (video_dir / "assets" / "stills").mkdir(parents=True)
    (video_dir / "assets" / "motion").mkdir(parents=True)
    (video_dir / "assets" / "stills" / "scene-01.png").write_bytes(b"source")
    (video_dir / "assets" / "voiceover" / "scene-01.mp3").write_bytes(
        b'obify fake generation\n{"asset_type": "voiceover", "prompt": "Motion timing."}'
    )
    (video_dir / "manifest.yaml").write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "title": "Motion",
                "slug": "motion",
                "output": {
                    "resolution": "1920x1080",
                    "framerate": 30,
                    "format": "mp4",
                    "codec": "h264",
                },
                "scenes": [
                    {
                        "id": "scene-01",
                        "voiceover": "assets/voiceover/scene-01.mp3",
                        "visual": {
                            "type": "generated_motion",
                            "source": "assets/stills/scene-01.png",
                            "output": "assets/motion/scene-01.mp4",
                            "generation": {
                                "provider": "fake",
                                "preset": "slow_product_push",
                                "duration_sec": 5,
                            },
                        },
                    }
                ],
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )


def test_build_motion_dry_run_only_plans_motion_jobs(tmp_path: Path):
    _write_motion_manifest(tmp_path)

    result = build_motion(tmp_path, dry_run=True)

    assert len(result.plan.jobs) == 1
    assert result.run.results[0].status == JobStatus.PENDING
    assert not (tmp_path / "cache" / "generation").exists()


def test_build_motion_dry_run_uses_cached_visual_clip_timing(tmp_path: Path):
    _write_motion_manifest(tmp_path)
    write_voiceover_timing_cache(
        tmp_path,
        [
            VoiceoverTimingEntry(
                scene_id="scene-01",
                voiceover="assets/voiceover/scene-01.mp3",
                duration_sec=7.25,
            )
        ],
    )

    result = build_motion(tmp_path, dry_run=True)

    motion = result.plan.jobs_for(AssetType.MOTION)[0]
    assert motion.params["duration_sec"] == pytest.approx(7.25)
    assert motion.params["start_sec"] == pytest.approx(0.0)
    assert motion.params["timing_source"] == "measured_visual_clip"


def test_build_motion_with_fake_provider_writes_output(tmp_path: Path):
    _write_motion_manifest(tmp_path)

    result = build_motion(
        tmp_path,
        providers=fake_provider_registry(),
        provider_override="fake",
    )

    assert result.run.ok
    assert result.run.results[0].status == JobStatus.SUCCEEDED
    output = tmp_path / "assets" / "motion" / "scene-01.mp4"
    assert output.exists()
    assert output.stat().st_size > 0


def test_build_motion_rejects_missing_source(tmp_path: Path):
    _write_motion_manifest(tmp_path)
    (tmp_path / "assets" / "stills" / "scene-01.png").unlink()

    with pytest.raises(MotionValidationError, match="source image missing"):
        build_motion(
            tmp_path,
            providers=fake_provider_registry(),
            provider_override="fake",
        )
