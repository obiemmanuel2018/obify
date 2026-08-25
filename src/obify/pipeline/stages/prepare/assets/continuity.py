"""Resolve prompt-authoritative, same-scene image continuity at generation time."""

from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
from pathlib import Path
from typing import Any

from obify.domain import AssetRef, AssetReference, AssetRequest
from obify.generation.providers.fal.image_compiler import normalized_references
from obify.pipeline.contracts.context import PipelineContext

from .imports import _is_supported_image_path

_ANATOMY_PROMPT_VERSION = 3


@dataclass(frozen=True)
class VisualContinuity:
    """A transient provider request and its inspectable continuity decision."""

    request: AssetRequest
    mode: str
    fingerprint: str
    previous_frame_request_id: str | None = None
    previous_frame_path: str | None = None


def resolve_visual_continuity(
    context: PipelineContext,
    request: AssetRequest,
    *,
    previous_frame: AssetRef | None,
    max_reference_images: int | None,
) -> VisualContinuity:
    """Attach a prior frame without allowing it to replace the current clip intent."""
    if not _is_visual_image_request(request):
        return _without_continuity(context, request)
    if not _usable_previous_frame(context, previous_frame, scene_id=request.scene_id):
        return _without_continuity(context, request)

    assert previous_frame is not None
    previous_frame_local_path = context.project.resolve(previous_frame.path).as_posix()
    existing_references = normalized_references(request)
    references = (*existing_references, AssetReference(previous_frame_local_path, "previous_frame"))
    reference_images = tuple(dict.fromkeys(reference.path for reference in references))
    has_capacity = max_reference_images is None or len(existing_references) < max_reference_images
    if not has_capacity:
        return _without_continuity(context, request)

    fingerprint = _continuity_fingerprint(context, request, previous_frame)
    metadata = {
        **request.metadata,
        "continuity_mode": "character_plus_previous_frame",
        "previous_frame_request_id": previous_frame.asset_id,
        "previous_frame_path": previous_frame_local_path,
        "resolved_reference_images": reference_images,
        "resolved_reference_count": len(reference_images),
        "continuity_fingerprint": fingerprint,
    }
    return VisualContinuity(
        request=replace(
            request,
            prompt=_with_anatomy_safety(request.prompt),
            reference_images=reference_images,
            references=references,
            metadata=metadata,
        ),
        mode="character_plus_previous_frame",
        fingerprint=fingerprint,
        previous_frame_request_id=previous_frame.asset_id,
        previous_frame_path=previous_frame_local_path,
    )


def continuity_stale_request_ids(
    context: PipelineContext,
    requests: tuple[AssetRequest, ...],
    assets_by_id: dict[str, AssetRef],
    *,
    max_reference_images: int | None = None,
) -> frozenset[str]:
    """Identify cached same-scene visuals whose upstream frame has changed or is legacy."""
    stale: set[str] = set()
    previous_by_scene: dict[str, AssetRef] = {}
    for request in requests:
        if not _is_visual_image_request(request):
            continue
        scene_id = request.scene_id or ""
        previous = previous_by_scene.get(scene_id)
        resolution = resolve_visual_continuity(
            context,
            request,
            previous_frame=previous,
            max_reference_images=max_reference_images,
        )
        asset = assets_by_id.get(request.request_id)
        if asset is not None and not asset_matches_continuity(asset, resolution):
            stale.add(request.request_id)
        candidate = assets_by_id.get(request.request_id)
        if _usable_previous_frame(context, candidate, scene_id=scene_id):
            previous_by_scene[scene_id] = candidate  # type: ignore[assignment]
        else:
            previous_by_scene.pop(scene_id, None)
    return frozenset(stale)


def asset_matches_continuity(asset: AssetRef, resolution: VisualContinuity) -> bool:
    """Keep only assets created from the exact continuity inputs now in effect."""
    metadata = asset.metadata or {}
    if resolution.mode == "character_only" and "continuity_fingerprint" not in metadata:
        # Legacy first-in-scene assets have no predecessor to migrate against.
        return True
    return (
        metadata.get("continuity_mode") == resolution.mode
        and metadata.get("continuity_fingerprint") == resolution.fingerprint
    )


def is_visual_image_request(request: AssetRequest) -> bool:
    return _is_visual_image_request(request)


def _without_continuity(
    context: PipelineContext, request: AssetRequest, *, previous_frame: AssetRef | None = None
) -> VisualContinuity:
    mode = "character_only"
    fingerprint = _continuity_fingerprint(context, request, previous_frame if previous_frame else None)
    metadata = {
        **request.metadata,
        "continuity_mode": mode,
        "previous_frame_request_id": None,
        "previous_frame_path": None,
        "resolved_reference_images": tuple(reference.path for reference in normalized_references(request)),
        "resolved_reference_count": len(normalized_references(request)),
        "continuity_fingerprint": fingerprint,
    }
    references = normalized_references(request)
    return VisualContinuity(
        request=replace(
            request,
            prompt=_with_anatomy_safety(request.prompt),
            reference_images=tuple(reference.path for reference in references),
            references=references,
            metadata=metadata,
        ),
        mode=mode,
        fingerprint=fingerprint,
    )


def _is_visual_image_request(request: AssetRequest) -> bool:
    return request.kind == "image" and request.purpose == "shot" and request.metadata.get("stage") == "visual"


def _usable_previous_frame(
    context: PipelineContext, asset: AssetRef | None, *, scene_id: str | None
) -> bool:
    if asset is None or asset.kind != "image" or asset.scene_id != scene_id:
        return False
    metadata = asset.metadata or {}
    quality = metadata.get("visual_quality")
    if (
        asset.status == "failed"
        or metadata.get("placeholder") is True
        or metadata.get("imported") is True
        or (isinstance(quality, dict) and quality.get("status") != "approved")
    ):
        return False
    path = context.project.resolve(asset.path)
    return _is_supported_image_path(path) and path.exists() and path.stat().st_size > 0


def _continuity_fingerprint(
    context: PipelineContext | None, request: AssetRequest, previous_frame: AssetRef | None
) -> str:
    previous_signature: dict[str, Any] | None = None
    if previous_frame is not None:
        path = context.project.resolve(previous_frame.path) if context is not None else Path(previous_frame.path)
        try:
            stat = path.stat()
            file_signature: tuple[int, int] | None = (stat.st_size, stat.st_mtime_ns)
        except OSError:
            file_signature = None
        previous_signature = {
            "asset_id": previous_frame.asset_id,
            "path": previous_frame.path,
            "file": file_signature,
        }
    payload = repr(
        (
            _ANATOMY_PROMPT_VERSION,
            request.request_id,
            request.prompt,
            request.reference_images,
            previous_signature,
        )
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _with_anatomy_safety(prompt: str | None) -> str:
    base = (prompt or "").strip()
    if not _mentions_people(base):
        return base
    anatomy = (
        "ANATOMY: natural, coherent human anatomy and believable hand poses; no extra, malformed, "
        "duplicated, or fused body parts."
    )
    return f"{base}\n\n{anatomy}" if base else anatomy


def _mentions_people(prompt: str) -> bool:
    """Add anatomy guidance only where the requested visual actually contains people."""
    text = prompt.lower()
    markers = (
        "person",
        "people",
        "person's",
        "man",
        "woman",
        "child",
        "boy",
        "girl",
        "adult",
        "face",
        "hand",
        "hands",
        "arm",
        "body",
        "character",
    )
    return any(marker in text for marker in markers)
