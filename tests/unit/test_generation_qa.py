from pathlib import Path

import pytest

from obify.generation.errors import GenerationOutputError
from obify.generation.models import AssetType, GenerationJob
from obify.generation.qa import inspect_generated_output


def test_inspect_generated_output_accepts_png(tmp_path: Path):
    path = tmp_path / "image.png"
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        b"\x00\x00\x00\rIHDR"
        b"\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00"
        b"\x90wS\xde"
    )
    job = GenerationJob(scene_id="s1", asset_type=AssetType.STILL, output_path=path)

    report = inspect_generated_output(job)

    assert report.ok


def test_inspect_generated_output_accepts_jpeg_bytes_with_png_extension(tmp_path: Path):
    path = tmp_path / "image.png"
    path.write_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00")
    job = GenerationJob(scene_id="s1", asset_type=AssetType.STILL, output_path=path)

    report = inspect_generated_output(job)

    assert report.ok
    assert report.detail == "jpeg image ok"


def test_inspect_generated_output_rejects_bad_png(tmp_path: Path):
    path = tmp_path / "image.png"
    path.write_bytes(b"not a png")
    job = GenerationJob(scene_id="s1", asset_type=AssetType.STILL, output_path=path)

    with pytest.raises(GenerationOutputError, match="readable PNG"):
        inspect_generated_output(job)


def test_inspect_generated_output_accepts_fake_provider_marker(tmp_path: Path):
    path = tmp_path / "clip.mp4"
    path.write_bytes(b"obify fake generation\n{}")
    job = GenerationJob(scene_id="s1", asset_type=AssetType.MOTION, output_path=path)

    report = inspect_generated_output(job)

    assert report.ok
    assert report.detail == "fake provider output"
