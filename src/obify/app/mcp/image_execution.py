"""Provider-neutral image-batch preparation and safe native-result import.

The visual pipeline owns request creation, continuity, and quality policy. This module
does not create a second planner: it compiles the same request that Fal receives and
only provides the local handoff needed when Codex generates the pixels.
"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from shutil import copy2
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from obify.domain import AssetRef, AssetRequest
from obify.generation.providers.fal.image_compiler import (
    CompiledFalImageRequest,
    compile_fal_image_request,
)
from obify.generation.providers.fal.image_profiles import resolve_image_profile
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.stages.prepare.assets.imports import _is_supported_image_path
from obify.pipeline.stages.prepare.assets.quality import deterministic_visual_report


class NativeImageImportError(ValueError):
    """Raised when a native result cannot be safely associated with a request."""


@dataclass(frozen=True)
class ImageCompileOptions:
    """The configured Fal compilation inputs shared by both image routes."""

    model: str
    reference_model: str | None = None
    model_profile: str = "auto"
    generation_arguments: dict[str, Any] | None = None
    max_reference_images: int | None = None


@dataclass(frozen=True)
class NativeImageRequest:
    """One exact image request Codex may generate after creator confirmation."""

    request_id: str
    request_fingerprint: str
    prompt: str
    reference_images: tuple[str, ...]
    reference_bindings: tuple[dict[str, str | int | None], ...]
    generation_arguments: dict[str, Any]
    exchange_path: str

    def as_payload(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "request_fingerprint": self.request_fingerprint,
            "prompt": self.prompt,
            "reference_images": self.reference_images,
            "reference_bindings": self.reference_bindings,
            "generation_arguments": self.generation_arguments,
            "exchange_path": self.exchange_path,
        }


@dataclass(frozen=True)
class NativeImageBatch:
    """A consent-gated, local exchange directory for native image output."""

    batch_id: str
    exchange_dir: Path
    requests: tuple[NativeImageRequest, ...]

    def as_payload(self) -> dict[str, Any]:
        return {
            "batch_id": self.batch_id,
            "disclosure": (
                "Codex native image generation will receive each compiled prompt and its selected "
                "local reference images. Obify cannot quote Codex account usage."
            ),
            "requests": tuple(request.as_payload() for request in self.requests),
        }


def prepare_native_image_batch(
    context: PipelineContext,
    requests: tuple[AssetRequest, ...],
    *,
    options: ImageCompileOptions,
    batch_id: str | None = None,
) -> NativeImageBatch:
    """Compile image requests once and reserve a project-owned native exchange folder."""

    if not requests:
        raise NativeImageImportError("A native image batch needs at least one image request.")
    if any(request.kind != "image" for request in requests):
        raise NativeImageImportError("Native image batches may contain image requests only.")
    batch_id = batch_id or uuid4().hex
    exchange_dir = context.cache.asset_artifact("native-image-exchange", batch_id)
    exchange_dir.mkdir(parents=True, exist_ok=False)
    prepared: list[NativeImageRequest] = []
    for request in requests:
        compiled = _compile(request, options)
        fingerprint = _native_fingerprint(request.request_id, compiled)
        exchange_path = exchange_dir / f"{request.request_id}.result.png"
        prepared.append(
            NativeImageRequest(
                request_id=request.request_id,
                request_fingerprint=fingerprint,
                prompt=compiled.prompt,
                reference_images=compiled.reference_images,
                reference_bindings=tuple(compiled.metadata["selected_references"]),
                generation_arguments=compiled.generation_arguments,
                exchange_path=exchange_path.as_posix(),
            )
        )
    batch = NativeImageBatch(batch_id=batch_id, exchange_dir=exchange_dir, requests=tuple(prepared))
    _write_batch_manifest(batch)
    return batch


def import_native_generated_image(
    context: PipelineContext,
    *,
    batch_id: str,
    request: AssetRequest,
    request_fingerprint: str,
    source_path: Path,
) -> AssetRef:
    """Validate and import an expected native image into Obify's canonical asset cache."""

    if request.kind != "image":
        raise NativeImageImportError("Only image requests may import native image results.")
    batch = _read_batch_manifest(context, batch_id)
    if not _native_batch_is_confirmed(context, batch_id):
        raise NativeImageImportError("Native image sharing has not been confirmed for this batch.")
    expected = next((item for item in batch["requests"] if item["request_id"] == request.request_id), None)
    if expected is None:
        raise NativeImageImportError("The request is not part of this native image batch.")
    if request_fingerprint != expected["request_fingerprint"]:
        raise NativeImageImportError("The native image request fingerprint is stale or does not match.")
    source = _safe_source_path(context, batch_id, source_path, expected["exchange_path"])
    if not source.exists() or source.stat().st_size <= 0 or not _is_supported_image_path(source):
        raise NativeImageImportError("The native image result is missing, empty, or not a supported image.")

    destination = context.cache.asset_artifact("image", f"{request.request_id}{source.suffix.lower()}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    copy2(source, destination)
    checksum = _checksum(destination)
    asset = AssetRef(
        asset_id=request.request_id,
        kind="image",
        path=context.project.relative_path(destination),
        scene_id=request.scene_id,
        beat_id=request.beat_id,
        duration_sec=request.duration_sec,
        metadata={
            "provider": "codex_native",
            "native_image": True,
            "source_request_id": request.request_id,
            "image_generation_fingerprint": request_fingerprint,
            "image_execution_route": "codex_native",
            "source_checksum_sha256": checksum,
            "reference_bindings": expected["reference_bindings"],
            "imported": True,
        },
    )
    report = deterministic_visual_report(context, request, asset)
    if report.status != "approved":
        destination.unlink(missing_ok=True)
        raise NativeImageImportError("The native result did not pass Obify's technical image gate.")
    return AssetRef(
        asset_id=asset.asset_id,
        kind=asset.kind,
        path=asset.path,
        scene_id=asset.scene_id,
        beat_id=asset.beat_id,
        duration_sec=asset.duration_sec,
        metadata={**asset.metadata, "visual_quality": report.to_metadata(), "visual_quality_approved": True},
    )


def confirm_native_image_batch(context: PipelineContext, batch_id: str) -> dict[str, Any]:
    """Persist creator consent before a skill sends the compiled payload to Codex."""

    _read_batch_manifest(context, batch_id)
    path = _native_consent_path(context, batch_id)
    payload = {
        "batch_id": batch_id,
        "route": "codex_native",
        "confirmed_at": datetime.now(timezone.utc).isoformat(),
        "disclosure_version": 1,
    }
    path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    return payload


def _compile(request: AssetRequest, options: ImageCompileOptions) -> CompiledFalImageRequest:
    profile = resolve_image_profile(
        model=options.model,
        reference_model=options.reference_model,
        requested=options.model_profile,
    )
    return compile_fal_image_request(
        request,
        model=options.model,
        reference_model=options.reference_model,
        profile=profile,
        generation_arguments=options.generation_arguments,
        configured_max_references=options.max_reference_images,
    )


def _native_fingerprint(request_id: str, compiled: CompiledFalImageRequest) -> str:
    payload = {
        "request_id": request_id,
        "compiled_fal_fingerprint": compiled.fingerprint,
        "prompt": compiled.prompt,
        "references": compiled.metadata["selected_references"],
        "arguments": compiled.generation_arguments,
    }
    return sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _batch_manifest_path(context: PipelineContext, batch_id: str) -> Path:
    return context.cache.asset_artifact("native-image-exchange", batch_id) / "batch.json"


def _native_consent_path(context: PipelineContext, batch_id: str) -> Path:
    return context.cache.asset_artifact("native-image-exchange", batch_id) / "consent.json"


def _native_batch_is_confirmed(context: PipelineContext, batch_id: str) -> bool:
    path = _native_consent_path(context, batch_id)
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return payload.get("batch_id") == batch_id and payload.get("route") == "codex_native"


def _write_batch_manifest(batch: NativeImageBatch) -> None:
    path = batch.exchange_dir / "batch.json"
    path.write_text(json.dumps(batch.as_payload(), indent=2, sort_keys=True), encoding="utf-8")


def _read_batch_manifest(context: PipelineContext, batch_id: str) -> dict[str, Any]:
    path = _batch_manifest_path(context, batch_id)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise NativeImageImportError("The native image batch is unavailable or corrupted.") from exc
    if not isinstance(value, dict) or not isinstance(value.get("requests"), list):
        raise NativeImageImportError("The native image batch manifest is invalid.")
    return value


def _safe_source_path(
    context: PipelineContext, batch_id: str, source_path: Path, expected_path: object
) -> Path:
    exchange_dir = context.cache.asset_artifact("native-image-exchange", batch_id).resolve()
    source = source_path.resolve()
    try:
        source.relative_to(exchange_dir)
    except ValueError as exc:
        raise NativeImageImportError("Native results must stay inside the Obify exchange directory.") from exc
    if not isinstance(expected_path, str) or source != Path(expected_path).resolve():
        raise NativeImageImportError("The native result does not match this request's exchange path.")
    return source


def _checksum(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()
