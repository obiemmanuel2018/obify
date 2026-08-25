from __future__ import annotations

from pathlib import Path

from obify.pipeline.stages.render.finishing import assembly_stage


def _video_probe(*, time_base: str, avg_frame_rate: str = "30/1") -> dict:
    return {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1280,
                "height": 720,
                "r_frame_rate": "30/1",
                "avg_frame_rate": avg_frame_rate,
                "time_base": time_base,
            }
        ],
        "format": {"duration": "10.0"},
    }


def test_mixed_time_bases_are_not_stream_copy_compatible(monkeypatch) -> None:
    probes = {
        Path("scene-001.mp4"): _video_probe(time_base="1/1000000", avg_frame_rate="647000000/22703333"),
        Path("scene-002.mp4"): _video_probe(time_base="1/15360"),
    }
    monkeypatch.setattr(
        assembly_stage,
        "_probe_media",
        lambda path, *, ffmpeg_exe: probes[path],
    )

    assert not assembly_stage._segments_stream_copy_compatible(
        list(probes), ffmpeg_exe="ffmpeg"
    )


def test_matching_stream_timing_is_stream_copy_compatible(monkeypatch) -> None:
    probes = {
        Path("scene-001.mp4"): _video_probe(time_base="1/15360"),
        Path("scene-002.mp4"): _video_probe(time_base="1/15360"),
    }
    monkeypatch.setattr(
        assembly_stage,
        "_probe_media",
        lambda path, *, ffmpeg_exe: probes[path],
    )

    assert assembly_stage._segments_stream_copy_compatible(list(probes), ffmpeg_exe="ffmpeg")
