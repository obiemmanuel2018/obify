from __future__ import annotations

from pathlib import Path
from obify.domain import AssetRef, AssetRequest
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from .providers import AssetProvider
from .validation import _inspect_image_asset, _request_reference_images, _int_value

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

def _asset_ref_available(context: PipelineContext, asset: AssetRef) -> bool:
    path = Path(asset.path)
    if not path.is_absolute():
        path = context.project.root / path
    return path.exists() and path.stat().st_size > 0

def _asset_satisfies_request(
    context: PipelineContext, request: AssetRequest | None, asset: AssetRef
) -> bool:
    if request is None:
        return True
    reference_count = len(_request_reference_images(request))
    if reference_count <= 0:
        return True
    metadata = asset.metadata or {}
    asset_reference_count = _int_value(
        metadata.get("reference_image_count") or metadata.get("reference_count")
    )
    if asset_reference_count < reference_count:
        return False
    return metadata.get("reference_model_used") is True

def _decisions_by_request(state: PipelineState) -> dict[str, object]:
    if state.asset_decisions is None:
        return {}
    return {decision.request_id: decision for decision in state.asset_decisions.decisions}

def _asset_with_decision(
    asset: AssetRef, decision: object | None, request: AssetRequest
) -> AssetRef:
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
        "cast",
        "thumbnail_style_lock",
        "visual_director_negative_prompt",
        "width",
        "height",
        "aspect_ratio",
        "clip_id",
        "character_ids",
        "composition_hints",
        "visual_anchor",
        "motion_style",
        "continuity_mode",
        "previous_frame_request_id",
        "previous_frame_path",
        "resolved_reference_images",
        "resolved_reference_count",
        "continuity_fingerprint",
        "image_model",
        "image_model_profile",
        "image_model_profile_version",
        "image_generation_fingerprint",
        "selected_references",
        "dropped_references",
        "reference_diagnostics",
        "effective_generation_arguments",
        "visual_style_lock",
        "visual_style_lock_version",
        "intentional_hold",
        "shot_summary",
        "sound_cue_id",
        "playback_mode",
        "story_purpose",
        "audio_role",
        "start_sec",
        "end_sec",
        "target_lufs",
        "duck_under_voiceover",
        "music_policy",
        "disallow_vocals",
    )
    metadata = {key: request.metadata[key] for key in preserved_keys if key in request.metadata}
    if request.prompt:
        metadata["visual_director_prompt"] = request.prompt
    return metadata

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
