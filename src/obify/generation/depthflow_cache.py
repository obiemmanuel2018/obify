from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from obify.core.hashing import file_sha256
from obify.generation.models import GenerationJob


DEPTHMAP_CACHE_VERSION = "v2-uint8"


def depthflow_depthmap_path(video_dir: Path, job: GenerationJob) -> Path:
    clip_id = _safe_key(str(job.params.get("clip_id") or job.scene_id))
    source_hash = "missing"
    if job.source_path is not None and job.source_path.exists():
        source_hash = file_sha256(job.source_path).split(":", 1)[-1][:12]
    return (
        video_dir
        / "cache"
        / "depthflow"
        / "depthmaps"
        / f"{clip_id}-{source_hash}-{DEPTHMAP_CACHE_VERSION}.png"
    )


def with_depthflow_depth_path(video_dir: Path, job: GenerationJob) -> GenerationJob:
    if job.provider != "depthflow":
        return job
    if job.params.get("depth_path"):
        return job
    params = {
        **job.params,
        "depth_path": str(depthflow_depthmap_path(video_dir, job)),
    }
    return replace(job, params=params)


def _safe_key(value: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "-" for ch in value)
    return safe or "clip"
