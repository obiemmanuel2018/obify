from __future__ import annotations

from pathlib import Path
from shutil import copy2

from obify.domain import AssetRef, AssetRequest
from obify.pipeline.contracts.context import PipelineContext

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
    if (
        source is None
        or not source.exists()
        or not _source_supported_for_kind(source, request.kind)
    ):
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
