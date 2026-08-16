from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from obify.domain.motion import MotionProviderRequest, MotionProviderResult
from obify.pipeline.context import PipelineContext


MOTION_CACHE_SCHEMA_VERSION = 5


def motion_request_fingerprint(context: PipelineContext, request: MotionProviderRequest) -> str:
    """Return a stable fingerprint for a provider request and its source media."""

    source_path = context.project.resolve(request.source_path)
    payload = {
        "schema": MOTION_CACHE_SCHEMA_VERSION,
        "clip_id": request.clip_id,
        "provider": request.provider,
        "source_path": context.project.relative_path(source_path),
        "source_fingerprint": _file_fingerprint(source_path),
        "output_path": request.output_path,
        "duration_sec": round(float(request.duration_sec), 3),
        "params": _cache_relevant_params(request.params),
        "metadata": _cache_relevant_metadata(request.metadata),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def reusable_motion_result(
    context: PipelineContext,
    *,
    request: MotionProviderRequest,
    result: MotionProviderResult | None,
    failed_quality_clip_ids: set[str] | None = None,
) -> MotionProviderResult | None:
    """Return an existing result only when it is safe to reuse."""

    if result is None or result.status != "rendered":
        return None
    if failed_quality_clip_ids and request.clip_id in failed_quality_clip_ids:
        return None
    output_path = context.project.resolve(result.output_path)
    if not output_path.exists() or output_path.stat().st_size <= 0:
        return None
    if result.report_path:
        report_path = context.project.resolve(result.report_path)
        if not report_path.exists() or report_path.stat().st_size <= 0:
            return None
    expected = motion_request_fingerprint(context, request)
    actual = _motion_cache_metadata(result).get("request_fingerprint")
    if actual != expected:
        return None
    return with_motion_cache_metadata(
        result,
        request_fingerprint=expected,
        cache_status="reused",
    )


def with_motion_cache_metadata(
    result: MotionProviderResult,
    *,
    request_fingerprint: str,
    cache_status: str,
) -> MotionProviderResult:
    metadata = dict(result.metadata)
    metadata["motion_cache"] = {
        "schema": MOTION_CACHE_SCHEMA_VERSION,
        "request_fingerprint": request_fingerprint,
        "status": cache_status,
    }
    return replace(result, metadata=metadata)


def _motion_cache_metadata(result: MotionProviderResult) -> dict[str, Any]:
    cache = result.metadata.get("motion_cache")
    if not isinstance(cache, dict) or cache.get("schema") != MOTION_CACHE_SCHEMA_VERSION:
        return {}
    return cache


def _cache_relevant_params(params: dict[str, Any]) -> dict[str, Any]:
    ignored = {
        "width",
        "height",
        "output_quality",
        "output_size_source",
    }
    return {key: value for key, value in params.items() if key not in ignored}

def _cache_relevant_metadata(metadata: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "source_asset_id",
        "scene_id",
        "clip_start_sec",
        "clip_end_sec",
        "sequence_id",
        "sequence_execution_strategy",
        "sequence_predecessor_clip_id",
        "sequence_fingerprint",
        "sequence_motion_handoff_delivered",
        "sequence_motion_handoff_source_clip_id",
        "sequence_motion_handoff_path",
    }
    return {key: value for key, value in metadata.items() if key in allowed}


def _file_fingerprint(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"exists": False}
    stat = path.stat()
    payload: dict[str, Any] = {
        "exists": True,
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }
    if stat.st_size <= 25 * 1024 * 1024:
        payload["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    return payload
