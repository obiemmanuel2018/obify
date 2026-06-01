from pathlib import Path

from obify.generation.depthflow_cache import depthflow_depthmap_path, with_depthflow_depth_path
from obify.generation.models import AssetType, GenerationJob


def test_depthflow_depthmap_path_uses_clip_id_and_source_hash(tmp_path: Path):
    source = tmp_path / "still.png"
    source.write_bytes(b"still")
    job = GenerationJob(
        scene_id="scene-01",
        asset_type=AssetType.MOTION,
        output_path=tmp_path / "assets" / "motion" / "scene-01.mp4",
        source_path=source,
        provider="depthflow",
        params={"clip_id": "scene-01/clip:01"},
    )

    path = depthflow_depthmap_path(tmp_path, job)

    assert path.parent == tmp_path / "cache" / "depthflow" / "depthmaps"
    assert path.name.startswith("scene-01-clip-01-")
    assert path.name.endswith("-v2-uint8.png")
    assert path.suffix == ".png"


def test_with_depthflow_depth_path_only_updates_depthflow_jobs(tmp_path: Path):
    source = tmp_path / "still.png"
    source.write_bytes(b"still")
    job = GenerationJob(
        scene_id="scene-01",
        asset_type=AssetType.MOTION,
        output_path=tmp_path / "assets" / "motion" / "scene-01.mp4",
        source_path=source,
        provider="depthflow",
        params={"clip_id": "scene-01_clip_01"},
    )

    updated = with_depthflow_depth_path(tmp_path, job)

    assert updated is not job
    assert str(updated.params["depth_path"]).startswith(
        str(tmp_path / "cache" / "depthflow" / "depthmaps")
    )

    fal_job = GenerationJob(
        scene_id="scene-01",
        asset_type=AssetType.MOTION,
        output_path=tmp_path / "assets" / "motion" / "scene-01.mp4",
        source_path=source,
        provider="fal",
        params={"clip_id": "scene-01_clip_01"},
    )
    assert with_depthflow_depth_path(tmp_path, fal_job) is fal_job
