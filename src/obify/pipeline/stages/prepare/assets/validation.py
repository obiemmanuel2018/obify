from __future__ import annotations

from obify.domain import AssetRef, AssetRequest
from obify.pipeline.contracts.context import PipelineContext
from .imports import _is_supported_image_path

class AssetDimensionError(ValueError):
    """Raised when an image asset violates the configured output size."""

def _inspect_image_asset(
    context: PipelineContext,
    request: AssetRequest | None,
    asset: AssetRef,
    *,
    allow_stale_output_aspect: bool = False,
) -> AssetRef | None:
    if asset.kind != "image":
        return asset
    if request is not None and request.kind != "image":
        return asset
    if asset.metadata.get("placeholder") is True:
        return asset
    path = context.project.resolve(asset.path)
    if not _is_supported_image_path(path) or not path.exists() or path.stat().st_size <= 0:
        return asset
    try:
        from PIL import Image, ImageOps, UnidentifiedImageError
    except ImportError:
        return asset

    try:
        with Image.open(path) as opened:
            image = ImageOps.exif_transpose(opened)
            source_width, source_height = image.size
            if source_width <= 0 or source_height <= 0:
                return asset
    except (OSError, ValueError, UnidentifiedImageError):
        return asset

    expected_size = _expected_output_image_size(context, request, asset)
    if expected_size is not None and not _same_aspect((source_width, source_height), expected_size):
        expected_width, expected_height = expected_size
        if allow_stale_output_aspect:
            return None
        raise AssetDimensionError(
            f"image asset {asset.asset_id} has {source_width}x{source_height}; "
            f"expected aspect {expected_width}:{expected_height} from output.aspect"
        )

    return AssetRef(
        asset_id=asset.asset_id,
        kind=asset.kind,
        path=asset.path,
        scene_id=asset.scene_id,
        beat_id=asset.beat_id,
        status=asset.status,
        duration_sec=asset.duration_sec,
        width=source_width,
        height=source_height,
        metadata={
            **asset.metadata,
            "image_inspected": True,
            "image_original_width": source_width,
            "image_original_height": source_height,
            "image_normalized": False,
        },
    )

def _same_aspect(actual: tuple[int, int], expected: tuple[int, int]) -> bool:
    actual_width, actual_height = actual
    expected_width, expected_height = expected
    return actual_width * expected_height == actual_height * expected_width

def _is_output_same_aspect_reuse(
    context: PipelineContext,
    request: AssetRequest | None,
    asset: AssetRef,
) -> bool:
    expected_size = _expected_output_image_size(context, request, asset)
    if expected_size is None or asset.width is None or asset.height is None:
        return False
    actual_size = (asset.width, asset.height)
    return actual_size != expected_size and _same_aspect(actual_size, expected_size)

def _expected_output_image_size(
    context: PipelineContext,
    request: AssetRequest | None,
    asset: AssetRef,
) -> tuple[int, int] | None:
    if not _requires_output_image_size(request, asset):
        return None
    output = context.settings.get("output_spec") if isinstance(context.settings, dict) else None
    if not isinstance(output, dict):
        return None
    width = output.get("width")
    height = output.get("height")
    if not isinstance(width, int) or isinstance(width, bool) or width <= 0:
        return None
    if not isinstance(height, int) or isinstance(height, bool) or height <= 0:
        return None
    return width, height

def _requires_output_image_size(request: AssetRequest | None, asset: AssetRef) -> bool:
    metadata = request.metadata if request is not None else asset.metadata
    if metadata.get("publish_thumbnail") is True or metadata.get("stage") == "thumbnail":
        return False
    asset_id = request.request_id if request is not None else asset.asset_id
    if str(asset_id).startswith("thumbnail-"):
        return False
    if request is None:
        return str(asset_id).startswith("visual-")
    return request.kind == "image"

def _request_reference_images(request: AssetRequest) -> tuple[str, ...]:
    return tuple(request.reference_images)

def _int_value(value: object) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0
