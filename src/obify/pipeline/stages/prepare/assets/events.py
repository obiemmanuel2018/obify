from __future__ import annotations

from pathlib import Path
from obify.domain import AssetRef, AssetRequest
from obify.pipeline.contracts.context import PipelineContext
from obify.progress import progress_event
from .imports import _import_source_path
from .validation import _request_reference_images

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
        "character_ids": request.character_ids,
        "continuity_mode": request.metadata.get("continuity_mode"),
        "previous_frame_request_id": request.metadata.get("previous_frame_request_id"),
        "previous_frame_path": request.metadata.get("previous_frame_path"),
        "resolved_reference_count": request.metadata.get("resolved_reference_count"),
        "continuity_fingerprint": request.metadata.get("continuity_fingerprint"),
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
