from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from shutil import copy2
from typing import Protocol

from obify.domain import AssetRef, AssetRequest
from .imports import _import_source_path, _is_supported_image_path, _is_supported_video_path
from .placeholders import _placeholder_body, _write_placeholder_png

class AssetProvider(Protocol):
    """Provider boundary for resolving asset requests into files."""

    name: str
    max_reference_images: int | None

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

    @property
    def max_reference_images(self) -> int | None:
        provider = self.providers.get("image", self.fallback)
        value = getattr(provider, "max_reference_images", None)
        return value() if callable(value) else value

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
                "reference_model_used": bool(request.reference_images),
                "reference_image_count": len(
                    tuple(request.reference_images or ())
                ),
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
                "reference_model_used": bool(request.reference_images),
                "reference_image_count": len(
                    tuple(request.reference_images or ())
                ),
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
                "reference_model_used": bool(request.reference_images),
                "reference_image_count": len(
                    tuple(request.reference_images or ())
                ),
            },
        )
