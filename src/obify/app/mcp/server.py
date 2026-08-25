"""Local stdio MCP entrypoint for the creator-facing Obify boundary."""

from __future__ import annotations

import argparse
from dataclasses import asdict
import os
from pathlib import Path
import shutil
import sys
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from obify.app.mcp.image_execution import (
    ImageCompileOptions,
    NativeImageImportError,
    confirm_native_image_batch,
    import_native_generated_image,
    prepare_native_image_batch,
)
from obify.app.settings import Settings, load_settings
from obify.app.runtime import default_runtime_layout
from obify.domain import AssetReference, AssetRequest
from obify.pipeline.contracts.context import PipelineContext


server = FastMCP(
    "Obify",
    instructions=(
        "Obify manages local video projects. Planning is free; paid work and native image sharing "
        "need explicit creator confirmation. Never infer project state from chat."
    ),
)


@server.tool(
    title="Check local Obify readiness",
    description="Inspect local runtime, FFmpeg, writable content storage, and configured provider capabilities.",
    annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=True),
)
def get_local_readiness() -> dict[str, Any]:
    """Return safe diagnostics without returning provider credentials."""

    settings = load_settings()
    content_root = settings.content_root.expanduser()
    parent = content_root if content_root.exists() else content_root.parent
    ffmpeg = settings.ffmpeg.exe or _bundled_ffmpeg() or shutil.which("ffmpeg")
    return {
        "ok": bool(ffmpeg) and parent.exists() and parent.is_dir(),
        "runtime": {"python": sys.version.split()[0], "platform": sys.platform},
        "content_root": content_root.as_posix(),
        "content_root_writable": _is_writable(parent),
        "ffmpeg_available": bool(ffmpeg),
        "providers": _provider_capabilities(settings),
        "next_action": _next_action(ffmpeg, parent),
    }


@server.tool(
    title="Prepare native Codex image batch",
    description=(
        "Compile canonical Obify image prompts and references for a creator-confirmed Codex native "
        "image batch. This does not generate or send images."
    ),
    annotations=ToolAnnotations(readOnlyHint=True, idempotentHint=False),
)
def prepare_native_image_batch_tool(
    project_root: str,
    requests: list[dict[str, Any]],
    model: str,
    reference_model: str | None = None,
    model_profile: str = "auto",
    generation_arguments: dict[str, Any] | None = None,
    max_reference_images: int | None = None,
) -> dict[str, Any]:
    """Prepare an immutable native handoff from already-planned Obify image requests."""

    context = _project_context(project_root)
    try:
        batch = prepare_native_image_batch(
            context,
            tuple(_asset_request(item) for item in requests),
            options=ImageCompileOptions(
                model=model,
                reference_model=reference_model,
                model_profile=model_profile,
                generation_arguments=generation_arguments,
                max_reference_images=max_reference_images,
            ),
        )
    except (NativeImageImportError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, **batch.as_payload()}


@server.tool(
    title="Confirm native Codex image sharing",
    description=(
        "Record creator confirmation that Codex may receive this batch's compiled prompts and "
        "selected local image references."
    ),
    annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True),
)
def confirm_native_image_batch_tool(project_root: str, batch_id: str) -> dict[str, Any]:
    """Persist the consent required before native generation or import."""

    try:
        return {"ok": True, **confirm_native_image_batch(_project_context(project_root), batch_id)}
    except NativeImageImportError as exc:
        return {"ok": False, "error": str(exc)}


@server.tool(
    title="Import native Codex image result",
    description=(
        "Import an expected native image result from Obify's local exchange directory into the "
        "canonical project asset path after technical validation."
    ),
    annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False),
)
def import_native_generated_image_tool(
    project_root: str,
    batch_id: str,
    request: dict[str, Any],
    request_fingerprint: str,
    source_path: str,
) -> dict[str, Any]:
    """Write a validated native result; invalid or external paths are always rejected."""

    context = _project_context(project_root)
    try:
        asset = import_native_generated_image(
            context,
            batch_id=batch_id,
            request=_asset_request(request),
            request_fingerprint=request_fingerprint,
            source_path=Path(source_path),
        )
    except (NativeImageImportError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "asset": asdict(asset)}


def _project_context(project_root: str) -> PipelineContext:
    root = Path(project_root).expanduser().resolve()
    return PipelineContext(project_root=root, episode_id=root.name)


def _asset_request(value: dict[str, Any]) -> AssetRequest:
    references = tuple(
        AssetReference(
            path=str(reference["path"]),
            role=str(reference["role"]),  # type: ignore[arg-type]
            character_id=reference.get("character_id"),
        )
        for reference in value.get("references", ())
        if isinstance(reference, dict) and reference.get("path") and reference.get("role")
    )
    return AssetRequest(
        request_id=str(value["request_id"]),
        kind="image",
        scene_id=value.get("scene_id"),
        prompt=value.get("prompt"),
        beat_id=value.get("beat_id"),
        reference_images=tuple(str(path) for path in value.get("reference_images", ())),
        references=references,
        metadata=dict(value.get("metadata") or {}),
    )


def _provider_capabilities(settings: Settings) -> dict[str, bool]:
    return {
        "fal": bool(settings.providers.fal.api_key),
        "elevenlabs": bool(settings.providers.elevenlabs.api_key),
        "openai": bool(settings.providers.openai.api_key),
        "anthropic": bool(settings.providers.anthropic.api_key),
        "tavily": bool(settings.providers.tavily.api_key),
    }


def _is_writable(path: Path) -> bool:
    return path.exists() and path.is_dir() and os.access(path, os.W_OK)


def _next_action(ffmpeg: str | None, parent: Path) -> str:
    if not parent.exists():
        return "Choose an existing local content location before rendering."
    if not ffmpeg:
        return "Install or configure FFmpeg before rendering; planning remains available."
    return "Create or open an episode, then plan the story."


def _bundled_ffmpeg() -> str | None:
    path = default_runtime_layout().bundled_executable("ffmpeg")
    return str(path) if path else None


def main() -> None:
    parser = argparse.ArgumentParser(prog="obify-mcp")
    parser.add_argument("command", nargs="?", default="serve", choices=("serve", "doctor"))
    args = parser.parse_args()
    if args.command == "doctor":
        import json

        print(json.dumps(get_local_readiness(), indent=2))
        return
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
