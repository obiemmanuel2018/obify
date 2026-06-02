from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from obify.core.hashing import file_sha256
from obify.core.run_context import utc_now_iso
from obify.generation.models import GenerationJob, JobStatus


@dataclass(frozen=True)
class CachedGenerationRequest:
    version: int
    input_hash: str
    scene_id: str
    asset_type: str
    provider: str | None
    model: str | None
    preset: str | None
    source_path: str | None
    output_path: str
    prompt: str | None
    params: dict[str, Any]
    created_at: str
    run_id: str | None = None


@dataclass(frozen=True)
class CachedGenerationResult:
    version: int
    input_hash: str
    status: str
    output_path: str
    provider_job_id: str | None
    error: str | None
    created_at: str
    attempts: int = 1
    run_id: str | None = None


def generation_cache_dir(video_dir: Path, asset_type: str) -> Path:
    return video_dir / "cache" / "generation" / asset_type


def request_path(video_dir: Path, job: GenerationJob) -> Path:
    return generation_cache_dir(video_dir, job.asset_type.value) / f"{_job_key(job)}.request.json"


def result_path(video_dir: Path, job: GenerationJob) -> Path:
    return generation_cache_dir(video_dir, job.asset_type.value) / f"{_job_key(job)}.result.json"


def generation_input_hash(job: GenerationJob, *, video_dir: Path) -> str:
    source_hash = None
    if job.source_path is not None and job.source_path.exists():
        source_hash = file_sha256(job.source_path)
    payload = {
        "asset_type": job.asset_type.value,
        "model": job.model,
        "output_path": _relative(job.output_path, video_dir),
        "params": job.params,
        "preset": job.preset,
        "prompt": job.prompt,
        "provider": job.provider,
        "scene_id": job.scene_id,
        "source_hash": source_hash,
        "source_path": _relative(job.source_path, video_dir) if job.source_path else None,
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"sha256:{hashlib.sha256(raw).hexdigest()}"


def build_cached_request(
    job: GenerationJob,
    *,
    video_dir: Path,
    run_id: str | None = None,
) -> CachedGenerationRequest:
    return CachedGenerationRequest(
        version=1,
        input_hash=generation_input_hash(job, video_dir=video_dir),
        scene_id=job.scene_id,
        asset_type=job.asset_type.value,
        provider=job.provider,
        model=job.model,
        preset=job.preset,
        source_path=_relative(job.source_path, video_dir) if job.source_path else None,
        output_path=_relative(job.output_path, video_dir),
        prompt=job.prompt,
        params=dict(sorted(job.params.items())),
        created_at=utc_now_iso(),
        run_id=run_id,
    )


def build_cached_result(
    job: GenerationJob,
    *,
    video_dir: Path,
    input_hash: str,
    status: JobStatus,
    provider_job_id: str | None = None,
    error: str | None = None,
    attempts: int = 1,
    run_id: str | None = None,
) -> CachedGenerationResult:
    return CachedGenerationResult(
        version=1,
        input_hash=input_hash,
        status=status.value,
        output_path=_relative(job.output_path, video_dir),
        provider_job_id=provider_job_id,
        error=error,
        created_at=utc_now_iso(),
        attempts=attempts,
        run_id=run_id,
    )


def load_cached_result(path: Path) -> CachedGenerationResult | None:
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("run_id", None)
    return CachedGenerationResult(**data)


def write_cached_request(path: Path, request: CachedGenerationRequest) -> None:
    _write_json(path, asdict(request))


def write_cached_result(path: Path, result: CachedGenerationResult) -> None:
    _write_json(path, asdict(result))


def write_generation_summary(
    video_dir: Path,
    data: dict[str, Any],
    *,
    scope_id: str | None = None,
) -> Path:
    path = video_dir / "cache" / "generation"
    if scope_id is not None:
        path = path / "scenes" / scope_id
    path /= "summary.json"
    _write_json(path, data)
    return path


def cached_result_matches(
    video_dir: Path,
    job: GenerationJob,
    *,
    input_hash: str,
) -> bool:
    cached = load_cached_result(result_path(video_dir, job))
    return (
        cached is not None
        and cached.input_hash == input_hash
        and cached.status in {JobStatus.SUCCEEDED.value, JobStatus.CACHED.value}
        and job.output_path.exists()
    )


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


def _job_key(job: GenerationJob) -> str:
    safe_scene = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "-" for ch in job.scene_id)
    parts = [safe_scene or "scene"]
    clip_id = job.params.get("clip_id")
    if isinstance(clip_id, str) and clip_id.strip():
        safe_clip = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "-" for ch in clip_id.strip())
        if safe_clip and safe_clip != parts[0]:
            parts.append(safe_clip)
    elif job.output_path.name:
        safe_output = "".join(
            ch if ch.isalnum() or ch in {"-", "_", "."} else "-"
            for ch in job.output_path.name
        )
        if safe_output:
            parts.append(safe_output)
    return "__".join(parts)


def _relative(path: Path | None, video_dir: Path) -> str | None:
    if path is None:
        return None
    try:
        return path.resolve().relative_to(video_dir.resolve()).as_posix()
    except ValueError:
        return str(path)
