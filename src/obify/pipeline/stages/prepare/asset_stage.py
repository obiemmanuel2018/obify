from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, replace
from pathlib import Path
from shutil import copy2
from typing import Protocol

from obify.agents import AgentRegistry
from obify.domain import AssetRef, AssetRequest
from obify.pipeline.context import PipelineContext
from obify.pipeline.stage_activity import emit_stage_activity
from obify.pipeline.state import PipelineState
from obify.progress import progress_event
from obify.quality.packaging import review_rendered_packaging
from obify.quality.thumbnails import publish_package_with_thumbnail_assets
from obify.storage import ArtifactRef


class AssetProvider(Protocol):
    """Provider boundary for resolving asset requests into files."""

    name: str

    def output_suffix(self, request: AssetRequest) -> str:
        """Return the file suffix this provider will write for a request."""

    def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
        """Generate or select an asset and return its resolved reference."""


class ImageAssetProvider(Protocol):
    """Provider boundary for resolving v2 image requests."""

    name: str

    def output_suffix(self, request: AssetRequest) -> str:
        """Return the image file suffix this provider will write."""

    def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
        """Generate or select an image asset and return its resolved reference."""


class AssetDimensionError(ValueError):
    """Raised when an image asset violates the configured output size."""


class VideoAssetProvider(Protocol):
    """Provider boundary for resolving v2 video requests."""

    name: str

    def output_suffix(self, request: AssetRequest) -> str:
        """Return the video file suffix this provider will write."""

    def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
        """Generate or select a video asset and return its resolved reference."""


@dataclass(frozen=True)
class RoutedAssetProvider:
    """Dispatch asset kinds to dedicated providers while retaining a safe fallback."""

    fallback: AssetProvider
    providers: dict[str, AssetProvider]
    name: str = "routed"

    def output_suffix(self, request: AssetRequest) -> str:
        return self.providers.get(request.kind, self.fallback).output_suffix(request)

    def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
        return self.providers.get(request.kind, self.fallback).generate(request, output_path)


@dataclass(frozen=True)
class DeterministicImageProvider:
    """Dependency-free local PNG provider used for cheap v2 smoke renders."""

    name: str = "deterministic_png"

    def output_suffix(self, request: AssetRequest) -> str:
        return ".png"

    def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        _write_placeholder_png(output_path, request)
        return AssetRef(
            asset_id=request.request_id,
            kind=request.kind,
            path=output_path.as_posix(),
            scene_id=request.scene_id,
            beat_id=request.beat_id,
            duration_sec=request.duration_sec,
            width=1280,
            height=720,
            metadata={
                "provider": self.name,
                "placeholder": True,
                "source_request_id": request.request_id,
            },
        )


@dataclass(frozen=True)
class PlaceholderVideoProvider:
    """Dependency-free placeholder provider for requested video assets."""

    name: str = "placeholder_video"

    def output_suffix(self, request: AssetRequest) -> str:
        return ".placeholder.txt"

    def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(_placeholder_body(request), encoding="utf-8")
        return AssetRef(
            asset_id=request.request_id,
            kind=request.kind,
            path=output_path.as_posix(),
            scene_id=request.scene_id,
            beat_id=request.beat_id,
            duration_sec=request.duration_sec,
            metadata={
                "provider": self.name,
                "placeholder": True,
                "source_request_id": request.request_id,
            },
        )


@dataclass(frozen=True)
class ImportedImageProvider:
    """Image provider that imports user-supplied local media with fallback."""

    fallback: ImageAssetProvider = DeterministicImageProvider()
    name: str = "imported_image"

    def output_suffix(self, request: AssetRequest) -> str:
        source = _import_source_path(request)
        if source is not None and source.exists() and _is_supported_image_path(source):
            return source.suffix.lower()
        return self.fallback.output_suffix(request)

    def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
        source = _import_source_path(request)
        if source is not None and source.exists() and _is_supported_image_path(source):
            output_path.parent.mkdir(parents=True, exist_ok=True)
            copy2(source, output_path)
            return AssetRef(
                asset_id=request.request_id,
                kind=request.kind,
                path=output_path.as_posix(),
                scene_id=request.scene_id,
                beat_id=request.beat_id,
                duration_sec=request.duration_sec,
                metadata={
                    "provider": self.name,
                    "placeholder": False,
                    "imported": True,
                    "source_request_id": request.request_id,
                    "source_path": source.as_posix(),
                },
            )

        asset = self.fallback.generate(request, output_path)
        reason = "missing_source_path" if source is None else "source_unavailable_or_unsupported"
        return AssetRef(
            asset_id=asset.asset_id,
            kind=asset.kind,
            path=asset.path,
            scene_id=asset.scene_id,
            beat_id=asset.beat_id,
            status=asset.status,
            duration_sec=asset.duration_sec,
            width=asset.width,
            height=asset.height,
            metadata={
                **asset.metadata,
                "provider": self.name,
                "fallback_provider": self.fallback.name,
                "import_fallback_reason": reason,
                **({"source_path": source.as_posix()} if source is not None else {}),
            },
        )


@dataclass(frozen=True)
class ImportedVideoProvider:
    """Video provider that imports user-supplied local media with fallback."""

    fallback: VideoAssetProvider = PlaceholderVideoProvider()
    name: str = "imported_video"

    def output_suffix(self, request: AssetRequest) -> str:
        source = _import_source_path(request)
        if source is not None and source.exists() and _is_supported_video_path(source):
            return source.suffix.lower()
        return self.fallback.output_suffix(request)

    def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
        source = _import_source_path(request)
        if source is not None and source.exists() and _is_supported_video_path(source):
            output_path.parent.mkdir(parents=True, exist_ok=True)
            copy2(source, output_path)
            return AssetRef(
                asset_id=request.request_id,
                kind=request.kind,
                path=output_path.as_posix(),
                scene_id=request.scene_id,
                beat_id=request.beat_id,
                duration_sec=request.duration_sec,
                metadata={
                    "provider": self.name,
                    "placeholder": False,
                    "imported": True,
                    "source_request_id": request.request_id,
                    "source_path": source.as_posix(),
                },
            )

        asset = self.fallback.generate(request, output_path)
        reason = "missing_source_path" if source is None else "source_unavailable_or_unsupported"
        return AssetRef(
            asset_id=asset.asset_id,
            kind=asset.kind,
            path=asset.path,
            scene_id=asset.scene_id,
            beat_id=asset.beat_id,
            status=asset.status,
            duration_sec=asset.duration_sec,
            width=asset.width,
            height=asset.height,
            metadata={
                **asset.metadata,
                "provider": self.name,
                "fallback_provider": self.fallback.name,
                "import_fallback_reason": reason,
                **({"source_path": source.as_posix()} if source is not None else {}),
            },
        )


@dataclass(frozen=True)
class PlaceholderAssetProvider:
    """Deterministic local provider used before real media generators are configured."""

    name: str = "placeholder"
    image_provider: ImageAssetProvider = DeterministicImageProvider()
    video_provider: VideoAssetProvider = PlaceholderVideoProvider()

    def output_suffix(self, request: AssetRequest) -> str:
        if request.kind == "image":
            return self.image_provider.output_suffix(request)
        if request.kind == "video":
            return self.video_provider.output_suffix(request)
        if request.kind in {"music", "sfx", "voiceover"}:
            return ".placeholder.txt"
        return ".json"

    def generate(self, request: AssetRequest, output_path: Path) -> AssetRef:
        if request.kind == "image":
            return self.image_provider.generate(request, output_path)
        if request.kind == "video":
            return self.video_provider.generate(request, output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(_placeholder_body(request), encoding="utf-8")
        return AssetRef(
            asset_id=request.request_id,
            kind=request.kind,
            path=output_path.as_posix(),
            scene_id=request.scene_id,
            beat_id=request.beat_id,
            duration_sec=request.duration_sec,
            metadata={
                "provider": self.name,
                "placeholder": True,
                "source_request_id": request.request_id,
            },
        )


@dataclass(frozen=True)
class AssetStage:
    """Resolve requested media into cached asset references."""

    provider: AssetProvider = PlaceholderAssetProvider()
    packaging_agents: AgentRegistry | None = None
    name: str = "assets"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.assets is None or not state.assets.requests:
            return state

        requests_by_id = {request.request_id: request for request in state.assets.requests}
        existing_asset_list: list[AssetRef] = []
        unavailable_asset_count = 0
        output_aspect_stale_asset_count = 0
        output_same_aspect_reused_asset_count = 0
        sequence_stale_request_ids: set[str] = set()
        for asset in state.assets.assets:
            request = requests_by_id.get(asset.asset_id)
            if not _asset_ref_available(context, asset):
                unavailable_asset_count += 1
                continue
            if not _asset_sequence_fingerprint_matches(request, asset):
                sequence_stale_request_ids.add(asset.asset_id)
                unavailable_asset_count += 1
                continue
            inspected = _inspect_image_asset(context, request, asset, allow_stale_output_aspect=True)
            if inspected is None:
                output_aspect_stale_asset_count += 1
                continue
            if _is_output_same_aspect_reuse(context, request, inspected):
                output_same_aspect_reused_asset_count += 1
            existing_asset_list.append(inspected)
        existing_assets = tuple(existing_asset_list)
        stale_asset_count = unavailable_asset_count + output_aspect_stale_asset_count
        existing_assets_by_id = {asset.asset_id: asset for asset in existing_assets}
        existing_ids = {asset.asset_id for asset in existing_assets}
        decisions_by_request = _decisions_by_request(state)
        generated_assets: list[AssetRef] = []
        executed_requests: list[AssetRequest] = []
        available_assets_by_id = dict(existing_assets_by_id)
        updated = state
        total_requests = len(state.assets.requests)
        emit_stage_activity(
            context,
            stage="assets",
            action="preparing asset requests",
            subject=f"{total_requests} request(s)",
            detail=(
                f"{len(existing_assets)} already resolved, {stale_asset_count} stale, "
                f"same-aspect reused={output_same_aspect_reused_asset_count}, "
                f"aspect changed={output_aspect_stale_asset_count}, provider={self.provider.name}"
            ),
            prefix="Asset Generator",
            metadata={
                "total": total_requests,
                "existing": len(existing_assets),
                "stale": stale_asset_count,
                "output_same_aspect_reused": output_same_aspect_reused_asset_count,
                "output_aspect_stale": output_aspect_stale_asset_count,
                "provider": self.provider.name,
            },
        )
        for index, request in enumerate(state.assets.requests, start=1):
            request = _bind_sequence_handoff(
                context, request, available_assets_by_id=available_assets_by_id
            )
            executed_requests.append(request)
            if request.request_id in existing_ids:
                _emit_asset_request_event(
                    context,
                    "asset_request_skipped",
                    request,
                    index=index,
                    total=total_requests,
                    action="reuse",
                    provider=self.provider.name,
                    asset=existing_assets_by_id.get(request.request_id),
                    reason="already_resolved",
                )
                continue
            decision = decisions_by_request.get(request.request_id)
            if request.metadata.get("asset_decision_kind") == "blocked":
                _emit_asset_request_event(
                    context,
                    "asset_request_skipped",
                    request,
                    index=index,
                    total=total_requests,
                    action="blocked",
                    provider=self.provider.name,
                    decision=decision,
                    reason=str(request.metadata.get("asset_decision_reason") or "blocked_by_asset_decision"),
                )
                continue
            output_path = _output_path(context, request, provider=self.provider)
            planned_action = _planned_asset_action(request)
            _emit_asset_request_event(
                context,
                "asset_request_started",
                request,
                index=index,
                total=total_requests,
                action=planned_action,
                provider=self.provider.name,
                output_path=output_path,
                decision=decision,
            )
            try:
                imported_asset = _import_asset(context, request, output_path, decision=decision)
                cached_asset = (
                    None
                    if imported_asset is not None
                    or request.request_id in sequence_stale_request_ids
                    else _cached_asset(context, request, output_path, provider=self.provider)
                )
                action = "import" if imported_asset is not None else "cache" if cached_asset is not None else "generate"
                asset = imported_asset or cached_asset or self.provider.generate(request, output_path)
                asset = _inspect_image_asset(context, request, asset)
            except Exception as exc:
                _emit_asset_request_event(
                    context,
                    "asset_request_failed",
                    request,
                    index=index,
                    total=total_requests,
                    action=planned_action,
                    provider=self.provider.name,
                    output_path=output_path,
                    decision=decision,
                    error=exc,
                )
                raise
            relative_asset = _relative_asset(context, _asset_with_decision(asset, decision, request))
            generated_assets.append(relative_asset)
            available_assets_by_id[request.request_id] = relative_asset
            _emit_asset_request_event(
                context,
                "asset_request_finished",
                request,
                index=index,
                total=total_requests,
                action=action,
                provider=str(relative_asset.metadata.get("provider") or self.provider.name),
                output_path=output_path,
                asset=relative_asset,
                decision=decision,
            )
            updated = updated.with_registered_artifact(
                ArtifactRef(
                    artifact_id=relative_asset.asset_id,
                    path=output_path,
                    kind=relative_asset.kind,
                    stage=self.name,
                    metadata={
                        "source_request_id": request.request_id,
                        **relative_asset.metadata,
                    },
                )
            )

        plan = type(state.assets)(
            requests=tuple(executed_requests),
            assets=(*existing_assets, *generated_assets),
            metadata={
                **state.assets.metadata,
                "asset_generation_stage": self.name,
                "generated_asset_count": len(generated_assets),
                "placeholder_asset_count": _placeholder_asset_count((*existing_assets, *generated_assets)),
                "imported_asset_count": _imported_asset_count((*existing_assets, *generated_assets)),
                "real_media_asset_count": _real_media_asset_count((*existing_assets, *generated_assets)),
                "reused_cached_asset_count": sum(1 for asset in generated_assets if asset.metadata.get("cached")),
                "stale_asset_ref_count": stale_asset_count,
                "unavailable_asset_ref_count": unavailable_asset_count,
                "output_same_aspect_reused_asset_count": output_same_aspect_reused_asset_count,
                "output_aspect_stale_asset_count": output_aspect_stale_asset_count,
                "sequence_stale_asset_count": len(sequence_stale_request_ids),
                "blocked_asset_request_count": sum(
                    1 for request in state.assets.requests if request.metadata.get("asset_decision_kind") == "blocked"
                ),
                "asset_provider": self.provider.name,
                **_provider_metadata(self.provider),
            },
        )
        updated = updated.with_assets(plan)
        if updated.publish_package is not None:
            publish_package = publish_package_with_thumbnail_assets(
                context, updated.publish_package, plan.assets
            )
            publish_package = review_rendered_packaging(
                context,
                publish_package,
                agents=self.packaging_agents,
            )
            updated = updated.with_publish_package(publish_package)
        return updated


def _emit_asset_request_event(
    context: PipelineContext,
    event_type: str,
    request: AssetRequest,
    *,
    index: int,
    total: int,
    action: str,
    provider: str,
    output_path: Path | None = None,
    asset: AssetRef | None = None,
    decision: object | None = None,
    reason: str | None = None,
    error: BaseException | None = None,
) -> None:
    progress = context.progress
    if progress is None:
        return
    metadata = _asset_request_metadata(
        context,
        request,
        index=index,
        total=total,
        action=action,
        provider=provider,
        output_path=output_path,
        asset=asset,
        decision=decision,
        reason=reason,
        error=error,
    )
    progress.emit(
        progress_event(
            event_type,  # type: ignore[arg-type]
            _asset_event_message(event_type, metadata),
            stage="assets",
            metadata=metadata,
        )
    )


def _asset_request_metadata(
    context: PipelineContext,
    request: AssetRequest,
    *,
    index: int,
    total: int,
    action: str,
    provider: str,
    output_path: Path | None,
    asset: AssetRef | None,
    decision: object | None,
    reason: str | None,
    error: BaseException | None,
) -> dict[str, object]:
    metadata: dict[str, object] = {
        "request_id": request.request_id,
        "kind": request.kind,
        "index": index,
        "total": total,
        "action": action,
        "provider": provider,
        "scene_id": request.scene_id,
        "beat_id": request.beat_id,
        "script_segment_id": request.script_segment_id,
        "clip_id": request.metadata.get("clip_id"),
        "request_stage": request.metadata.get("stage"),
        "decision_id": request.metadata.get("asset_decision_id"),
        "decision_kind": request.metadata.get("asset_decision_kind"),
        "decision_reason": request.metadata.get("asset_decision_reason"),
        "source_path": request.metadata.get("source_path"),
        "source_hint": request.metadata.get("source_hint"),
        "reference_image_count": len(_request_reference_images(request)),
        "visible_characters": request.metadata.get("visible_characters") or request.metadata.get("character_ids"),
        "prompt_preview": _prompt_preview(request.prompt),
    }
    if output_path is not None:
        metadata["output_path"] = context.project.relative_path(output_path)
        metadata["output_path_absolute"] = str(output_path)
    if decision is not None:
        metadata["decision_estimated_cost"] = getattr(decision, "estimated_cost", None)
        metadata["decision_source_path"] = getattr(decision, "source_path", None)
    if asset is not None:
        metadata.update(
            {
                "asset_id": asset.asset_id,
                "asset_path": asset.path,
                "asset_status": asset.status,
                "duration_sec": asset.duration_sec,
                "width": asset.width,
                "height": asset.height,
                "cached": asset.metadata.get("cached") is True,
                "imported": asset.metadata.get("imported") is True,
                "placeholder": asset.metadata.get("placeholder") is True,
                "image_normalized": asset.metadata.get("image_normalized"),
                "asset_provider": asset.metadata.get("provider"),
            }
        )
    if reason:
        metadata["reason"] = reason
    if error is not None:
        metadata["error"] = str(error)
    return {key: value for key, value in metadata.items() if value not in (None, "", (), [])}


def _asset_event_message(event_type: str, metadata: dict[str, object]) -> str:
    request_id = str(metadata.get("request_id") or "asset")
    kind = str(metadata.get("kind") or "asset")
    action = str(metadata.get("action") or "process")
    progress = f"{metadata.get('index')}/{metadata.get('total')}"
    if event_type == "asset_request_started":
        return f"Asset {progress} {action} started: {request_id} [{kind}]"
    if event_type == "asset_request_finished":
        return f"Asset {progress} {action} finished: {request_id} [{kind}]"
    if event_type == "asset_request_skipped":
        reason = metadata.get("reason") or action
        return f"Asset {progress} skipped: {request_id} [{kind}] ({reason})"
    if event_type == "asset_request_failed":
        return f"Asset {progress} failed: {request_id} [{kind}]"
    return f"Asset {progress}: {request_id} [{kind}]"


def _planned_asset_action(request: AssetRequest) -> str:
    decision_kind = request.metadata.get("asset_decision_kind")
    if isinstance(decision_kind, str) and decision_kind:
        return decision_kind
    if _import_source_path(request) is not None:
        return "import"
    return "generate"


def _prompt_preview(value: str | None, *, limit: int = 180) -> str | None:
    if value is None:
        return None
    text = " ".join(value.split())
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def _placeholder_asset_count(assets: tuple[AssetRef, ...]) -> int:
    return sum(1 for asset in assets if asset.metadata.get("placeholder") is True)


def _imported_asset_count(assets: tuple[AssetRef, ...]) -> int:
    return sum(1 for asset in assets if asset.metadata.get("imported") is True)


def _real_media_asset_count(assets: tuple[AssetRef, ...]) -> int:
    return sum(1 for asset in assets if asset.metadata.get("placeholder") is not True)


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


def _output_path(context: PipelineContext, request: AssetRequest, *, provider: AssetProvider) -> Path:
    source = _import_source_path(request)
    if request.metadata.get("asset_decision_kind") == "import" and source is not None and _source_supported_for_kind(source, request.kind):
        return context.cache.asset_artifact(request.kind, f"{request.request_id}{source.suffix.lower()}")
    suffix = provider.output_suffix(request)
    return context.cache.asset_artifact(request.kind, f"{request.request_id}{suffix}")


def _import_asset(
    context: PipelineContext,
    request: AssetRequest,
    output_path: Path,
    *,
    decision: object | None,
) -> AssetRef | None:
    if request.metadata.get("asset_decision_kind") != "import":
        return None
    source = _import_source_path(request)
    if source is None or not source.exists() or not _source_supported_for_kind(source, request.kind):
        return None
    output_path.parent.mkdir(parents=True, exist_ok=True)
    copy2(source, output_path)
    return AssetRef(
        asset_id=request.request_id,
        kind=request.kind,
        path=output_path.as_posix(),
        scene_id=request.scene_id,
        beat_id=request.beat_id,
        duration_sec=request.duration_sec,
        metadata={
            "provider": "import",
            "placeholder": False,
            "imported": True,
            "source_request_id": request.request_id,
            "source_path": source.as_posix(),
            "asset_decision_source_path": getattr(decision, "source_path", None),
        },
    )


def _cached_asset(
    context: PipelineContext,
    request: AssetRequest,
    output_path: Path,
    *,
    provider: AssetProvider,
) -> AssetRef | None:
    if not output_path.exists() or output_path.stat().st_size <= 0:
        return None
    placeholder = _cached_output_is_placeholder(output_path, provider=provider)
    asset = AssetRef(
        asset_id=request.request_id,
        kind=request.kind,
        path=output_path.as_posix(),
        scene_id=request.scene_id,
        beat_id=request.beat_id,
        duration_sec=request.duration_sec,
        metadata={
            "provider": provider.name,
            "placeholder": placeholder,
            "cached": True,
            "cache_policy": "reuse_existing_output",
            "source_request_id": request.request_id,
            "cache_path": context.project.relative_path(output_path),
        },
    )
    return _inspect_image_asset(context, request, asset, allow_stale_output_aspect=True)

def _cached_output_is_placeholder(output_path: Path, *, provider: AssetProvider) -> bool:
    provider_name = getattr(provider, "name", "")
    if provider_name in {"placeholder", "deterministic_png", "placeholder_video"}:
        return True
    return output_path.name.endswith(".placeholder.txt")


def _provider_metadata(provider: AssetProvider) -> dict[str, str]:
    metadata: dict[str, str] = {}
    image_provider = getattr(provider, "image_provider", None)
    if image_provider is not None:
        metadata["image_asset_provider"] = image_provider.name
    video_provider = getattr(provider, "video_provider", None)
    if video_provider is not None:
        metadata["video_asset_provider"] = video_provider.name
    routed = getattr(provider, "providers", None)
    if isinstance(routed, dict):
        metadata["routed_asset_providers"] = ",".join(
            f"{kind}:{candidate.name}" for kind, candidate in sorted(routed.items())
        )
    return metadata


def _asset_ref_available(context: PipelineContext, asset: AssetRef) -> bool:
    path = Path(asset.path)
    if not path.is_absolute():
        path = context.project.root / path
    return path.exists() and path.stat().st_size > 0


def _asset_sequence_fingerprint_matches(
    request: AssetRequest | None, asset: AssetRef
) -> bool:
    if request is None:
        return True
    expected = request.metadata.get("sequence_fingerprint")
    if not expected:
        return True
    return asset.metadata.get("sequence_fingerprint") == expected


def _bind_sequence_handoff(
    context: PipelineContext,
    request: AssetRequest,
    *,
    available_assets_by_id: dict[str, AssetRef],
) -> AssetRequest:
    predecessor_id = request.metadata.get("sequence_predecessor_request_id")
    if not isinstance(predecessor_id, str) or not predecessor_id.strip():
        return request
    predecessor = available_assets_by_id.get(predecessor_id)
    if predecessor is None:
        return replace(
            request,
            metadata={
                **request.metadata,
                "sequence_handoff_delivered": False,
                "sequence_handoff_fallback_reason": "predecessor_asset_unavailable",
            },
        )
    path = context.project.resolve(predecessor.path).as_posix()
    base_references = request.metadata.get("reference_images") or ()
    if isinstance(base_references, str):
        base_references = (base_references,)
    references = tuple(dict.fromkeys((
        *(str(item) for item in base_references if str(item).strip()),
        path,
    )))
    manifest = request.metadata.get("reference_manifest") or ()
    if isinstance(manifest, str):
        manifest = (manifest,)
    sequence_manifest = (
        f"Reference image {len(references)} -> previous approved frame from "
        f"{predecessor_id}, sequence continuity only"
    )
    return replace(
        request,
        metadata={
            **request.metadata,
            "reference_images": references,
            "sequence_reference_images": (path,),
            "sequence_handoff_path": path,
            "sequence_handoff_delivered": True,
            "sequence_handoff_fallback_reason": None,
            "reference_manifest": (*tuple(manifest), sequence_manifest),
        },
    )


def _asset_satisfies_request(context: PipelineContext, request: AssetRequest | None, asset: AssetRef) -> bool:
    if request is None:
        return True
    required = request.metadata.get("required_reference_images")
    if isinstance(required, str):
        required = (required,)
    reference_count = (
        len(tuple(required))
        if isinstance(required, (list, tuple))
        else len(_request_reference_images(request))
    )
    if reference_count <= 0:
        return True
    metadata = asset.metadata or {}
    asset_reference_count = _int_value(metadata.get("reference_image_count") or metadata.get("reference_count"))
    if asset_reference_count < reference_count:
        return False
    return metadata.get("reference_model_used") is True or metadata.get("character_reference_rule_applied") is True


def _request_reference_images(request: AssetRequest) -> tuple[str, ...]:
    raw = request.metadata.get("reference_images") or ()
    if isinstance(raw, str):
        raw = (raw,)
    if isinstance(raw, (list, tuple)):
        return tuple(str(path).strip() for path in raw if str(path).strip())
    return ()


def _int_value(value: object) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0


def _decisions_by_request(state: PipelineState) -> dict[str, object]:
    if state.asset_decisions is None:
        return {}
    return {decision.request_id: decision for decision in state.asset_decisions.decisions}


def _asset_with_decision(asset: AssetRef, decision: object | None, request: AssetRequest) -> AssetRef:
    metadata = dict(asset.metadata)
    metadata.update(
        {
            **_request_metadata_for_asset(request),
            "asset_decision_id": request.metadata.get("asset_decision_id"),
            "asset_decision_kind": request.metadata.get("asset_decision_kind"),
            "asset_decision_reason": request.metadata.get("asset_decision_reason"),
        }
    )
    if decision is not None:
        metadata["asset_decision_source_path"] = getattr(decision, "source_path", None)
        metadata["asset_decision_estimated_cost"] = getattr(decision, "estimated_cost", None)
    return AssetRef(
        asset_id=asset.asset_id,
        kind=asset.kind,
        path=asset.path,
        scene_id=asset.scene_id,
        beat_id=asset.beat_id,
        status=asset.status,
        duration_sec=asset.duration_sec,
        width=asset.width,
        height=asset.height,
        metadata=metadata,
    )


def _request_metadata_for_asset(request: AssetRequest) -> dict[str, object]:
    preserved_keys = (
        "stage",
        "publish_thumbnail",
        "title",
        "concept_id",
        "overlay_text",
        "source_hint",
        "source_asset_id",
        "reference_images",
        "required_reference_images",
        "reference_manifest",
        "character_reference_images",
        "character_reference_set_ids",
        "look_reference_images",
        "ensemble_profiles",
        "cast",
        "thumbnail_style_lock",
        "visual_director_prompt",
        "visual_director_negative_prompt",
        "width",
        "height",
        "aspect_ratio",
        "clip_id",
        "character_ids",
        "visible_characters",
        "composition_hints",
        "visual_anchor",
        "motion_style",
        "sequence_id",
        "sequence_type",
        "sequence_confidence",
        "sequence_execution_strategy",
        "sequence_order",
        "sequence_predecessor_clip_id",
        "sequence_predecessor_request_id",
        "sequence_handoff_required",
        "sequence_handoff_path",
        "sequence_handoff_delivered",
        "sequence_handoff_fallback_reason",
        "sequence_reference_images",
        "sequence_fingerprint",
        "sequence_start_state",
        "sequence_end_state",
        "sequence_action_delta",
        "sequence_anchors",
    )
    return {key: request.metadata[key] for key in preserved_keys if key in request.metadata}


def _import_source_path(request: AssetRequest) -> Path | None:
    for key in ("source_path", "local_path", "image_path", "video_path"):
        value = request.metadata.get(key)
        if isinstance(value, str) and value.strip():
            return Path(value)
    return None


def _is_supported_image_path(path: Path) -> bool:
    return path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}


def _is_supported_video_path(path: Path) -> bool:
    return path.suffix.lower() in {".mp4", ".mov", ".mkv", ".webm"}


def _is_supported_audio_path(path: Path) -> bool:
    return path.suffix.lower() in {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}


def _source_supported_for_kind(path: Path, kind: str) -> bool:
    if kind == "image":
        return _is_supported_image_path(path)
    if kind == "video":
        return _is_supported_video_path(path)
    if kind in {"music", "sfx", "voiceover"}:
        return _is_supported_audio_path(path)
    if kind == "subtitle":
        return path.suffix.lower() in {".srt", ".vtt", ".ass"}
    return path.exists()


def _relative_asset(context: PipelineContext, asset: AssetRef) -> AssetRef:
    return AssetRef(
        asset_id=asset.asset_id,
        kind=asset.kind,
        path=context.project.relative_path(Path(asset.path)),
        scene_id=asset.scene_id,
        beat_id=asset.beat_id,
        status=asset.status,
        duration_sec=asset.duration_sec,
        width=asset.width,
        height=asset.height,
        metadata=asset.metadata,
    )


def _placeholder_body(request: AssetRequest) -> str:
    lines = [
        f"asset_request_id: {request.request_id}",
        f"kind: {request.kind}",
        f"scene_id: {request.scene_id or ''}",
        f"beat_id: {request.beat_id or ''}",
        f"duration_sec: {request.duration_sec or ''}",
        f"prompt: {request.prompt or ''}",
        f"style_tags: {', '.join(request.style_tags)}",
    ]
    return "\n".join(lines) + "\n"


def _write_placeholder_png(path: Path, request: AssetRequest) -> None:
    width = 1280
    height = 720
    background = _placeholder_color(request.request_id)
    accent = tuple(min(255, channel + 42) for channel in background)
    dark = tuple(max(0, channel - 18) for channel in background)
    accent_pixel = bytes(accent)
    background_pixel = bytes(background)
    dark_pixel = bytes(dark)
    border = b"\x00" + accent_pixel * width
    row_a = b"\x00" + accent_pixel * 18 + background_pixel * (width - 36) + accent_pixel * 18
    row_b = b"\x00" + accent_pixel * 18 + dark_pixel * (width - 36) + accent_pixel * 18
    rows = []
    for y in range(height):
        if y < 18 or y >= height - 18:
            rows.append(border)
        elif (y // 80) % 2 == 0:
            rows.append(row_a)
        else:
            rows.append(row_b)
    raw = b"".join(rows)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + _png_chunk(b"IDAT", zlib.compress(raw, level=6))
        + _png_chunk(b"IEND", b"")
    )


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    checksum = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", checksum)


def _placeholder_color(seed: str) -> tuple[int, int, int]:
    total = sum(ord(char) for char in seed)
    palette = (
        (28, 40, 60),
        (35, 54, 42),
        (57, 42, 62),
        (70, 58, 30),
        (30, 63, 70),
    )
    return palette[total % len(palette)]
