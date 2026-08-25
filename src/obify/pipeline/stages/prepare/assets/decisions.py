from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from obify.domain import AssetDecision, AssetDecisionPlan, AssetPlan, AssetRequest
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.quality.thumbnails import thumbnail_asset_requests
from .budget import _apply_cost_budget, _budget_summary, _estimated_cost
from .continuity import continuity_stale_request_ids
from .media_library import _approved_media_entries, _matching_approved_media, _matching_media_library_item, _resolve_project_path
from .style import with_current_visual_style_locks

class AssetDecisionError(ValueError):
    """Raised when asset generation would happen without an auditable decision."""


@dataclass(frozen=True)
class AssetDecisionStage:
    """Create an auditable decision for every requested production asset."""

    name: str = "asset_decisions"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        state = _with_prepare_thumbnail_requests(context, state, stage_name=self.name)
        if state.assets is not None:
            assets, style_refreshed = with_current_visual_style_locks(context, state.assets)
            if style_refreshed:
                # Style changes affect the provider prompt and therefore both cost
                # decisions and asset-cache validity.
                state = replace(state.with_assets(assets), asset_decisions=None)
        if state.asset_decisions is not None and _covers_requests(context, state):
            return state
        if state.assets is None or not state.assets.requests:
            return state.with_asset_decisions(
                AssetDecisionPlan(metadata={"stage": self.name, "request_count": 0, "decision_count": 0})
            )

        existing_assets = {
            asset.asset_id: asset
            for asset in state.assets.assets
            if _asset_ref_available(context, asset)
        }
        continuity_stale = continuity_stale_request_ids(
            context, state.assets.requests, existing_assets
        )
        decision_existing_assets = {
            request_id: asset
            for request_id, asset in existing_assets.items()
            if request_id not in continuity_stale
        }
        stale_asset_count = len(state.assets.assets) - len(existing_assets) + len(continuity_stale)
        approved_media = tuple(_approved_media_entries(context.settings))
        decisions: list[AssetDecision] = []
        requests: list[AssetRequest] = []
        for index, request in enumerate(state.assets.requests, start=1):
            decision = _decision_for_request(
                context,
                request,
                index=index,
                existing_assets=decision_existing_assets,
                approved_media=approved_media,
                continuity_stale=request.request_id in continuity_stale,
            )
            decisions.append(decision)
        decisions = _apply_cost_budget(context.settings, decisions)
        decision_by_request_id = {decision.request_id: decision for decision in decisions}
        for request in state.assets.requests:
            requests.append(_request_with_decision(request, decision_by_request_id[request.request_id]))

        estimated_paid_cost = round(sum(decision.estimated_cost or 0.0 for decision in decisions), 4)
        plan = AssetDecisionPlan(
            decisions=tuple(decisions),
            metadata={
                "stage": self.name,
                "request_count": len(state.assets.requests),
                "decision_count": len(decisions),
                "force_regenerate": _force_regenerate_enabled(context.settings),
                "estimated_paid_cost": estimated_paid_cost,
                "by_kind": _decision_counts(decisions),
                "safety_review": _decision_safety_review(decisions),
                "budget": _budget_summary(context.settings, decisions),
                "decision_summary": _decision_summary(decisions),
            },
        )
        assets = AssetPlan(
            requests=tuple(requests),
            assets=state.assets.assets,
            metadata={
                **state.assets.metadata,
                "asset_decision_stage": self.name,
                "asset_decision_count": len(decisions),
                "stale_asset_ref_count": stale_asset_count,
                "continuity_stale_request_count": len(continuity_stale),
            },
        )
        return state.with_assets(assets).with_asset_decisions(plan)

def _with_prepare_thumbnail_requests(
    context: PipelineContext,
    state: PipelineState,
    *,
    stage_name: str,
) -> PipelineState:
    if state.publish_package is None:
        return state
    existing = state.assets or AssetPlan()
    thumbnail_requests = thumbnail_asset_requests(
        state.publish_package,
        settings=context.settings,
        project_root=context.project.root,
        source_assets=existing.assets,
    )
    plan = AssetPlan(
        requests=(
            *(request for request in existing.requests if request.metadata.get("stage") != "thumbnail"),
            *thumbnail_requests,
        ),
        assets=existing.assets,
        metadata={
            **existing.metadata,
            "upload_package_source": "plan",
            "publish_thumbnail_request_count": len(thumbnail_requests),
        },
    )
    return state.with_assets(plan).with_artifact(
        "thumbnail_assets",
        {
            "stage": stage_name,
            "source_manifest_path": "cache/plans/publish-package.json",
            "thumbnail_request_count": len(thumbnail_requests),
        },
    )

def _covers_requests(context: PipelineContext, state: PipelineState) -> bool:
    if state.assets is None or state.asset_decisions is None:
        return False
    decisions = {decision.request_id: decision for decision in state.asset_decisions.decisions}
    assets = {asset.asset_id: asset for asset in state.assets.assets}
    if continuity_stale_request_ids(context, state.assets.requests, assets):
        return False
    for request in state.assets.requests:
        decision = decisions.get(request.request_id)
        if decision is None:
            return False
        asset = assets.get(request.request_id)
        if decision.kind in {"reuse", "cache"}:
            if asset is None or not _asset_ref_available(context, asset):
                return False
    return True

def _decision_for_request(
    context: PipelineContext,
    request: AssetRequest,
    *,
    index: int,
    existing_assets: dict[str, Any],
    approved_media: tuple[dict[str, Any], ...],
    continuity_stale: bool = False,
) -> AssetDecision:
    force_regenerate = _force_regenerate_enabled(context.settings, request)
    clip_id = request.metadata.get("clip_id") if isinstance(request.metadata.get("clip_id"), str) else None
    source_path = _explicit_source_path(request)
    cached_path = _expected_cached_path(context, request)
    missing_explicit_source: Path | None = None

    existing_asset = existing_assets.get(request.request_id)
    if existing_asset is not None and not force_regenerate:
        return _decision(
            request,
            index=index,
            kind="reuse",
            reason="Resolved asset already exists in the current asset plan.",
            clip_id=clip_id,
            source_path=None,
            estimated_cost=0.0,
            metadata={"reuse_source": "asset_plan"},
        )

    if source_path is not None and not force_regenerate:
        resolved = _resolve_project_path(context, source_path)
        if resolved.exists():
            import_source = str(request.metadata.get("source") or "request_metadata")
            metadata = {"import_source": import_source}
            for key in ("media_library_scope", "media_library_match_score", "media_library_match_reason"):
                if key in request.metadata:
                    metadata[key] = request.metadata[key]
            return _decision(
                request,
                index=index,
                kind="import",
                reason="Explicit user media is available and must be used before generation.",
                clip_id=clip_id,
                source_path=resolved.as_posix(),
                estimated_cost=0.0,
                metadata=metadata,
            )
        # A stale handoff path must not suppress a concrete, request-scoped cache
        # output. This occurs when a creator supplies a replacement still after a
        # prior local-media path was removed. The cache branch below remains
        # request-scoped and is only considered when an output actually exists.
        missing_explicit_source = resolved

    approved = _matching_approved_media(context, request, approved_media)
    if approved is not None and not force_regenerate:
        approved_path = _resolve_project_path(context, str(approved["source_path"]))
        return _decision(
            request,
            index=index,
            kind="import",
            reason="Approved episode/channel media matches this request and is preferred before generation.",
            clip_id=clip_id,
            source_path=approved_path.as_posix(),
            estimated_cost=0.0,
            metadata={"import_source": approved.get("source", "approved_media")},
        )

    library_match = _matching_media_library_item(context, request)
    if library_match is not None and not force_regenerate:
        return _decision(
            request,
            index=index,
            kind="import",
            reason="Episode/channel media library matches this request and is preferred before generation.",
            clip_id=clip_id,
            source_path=library_match["source_path"],
            estimated_cost=0.0,
            metadata={
                "import_source": "media_library",
                "media_library_scope": library_match["scope"],
                "media_library_match_score": library_match["score"],
                "media_library_match_reason": library_match["reason"],
                "media_library_root": library_match.get("root"),
            },
        )

    if (
        cached_path.exists()
        and cached_path.stat().st_size > 0
        and not force_regenerate
        and not continuity_stale
    ):
        return _decision(
            request,
            index=index,
            kind="cache",
            reason="A cached generated output exists for this request.",
            clip_id=clip_id,
            source_path=cached_path.as_posix(),
            estimated_cost=0.0,
            metadata={"cache_path": context.project.relative_path(cached_path)},
        )

    if missing_explicit_source is not None:
        return _decision(
            request,
            index=index,
            kind="blocked",
            reason="Explicit user media was requested but the source file is missing.",
            clip_id=clip_id,
            source_path=missing_explicit_source.as_posix(),
            estimated_cost=0.0,
            metadata={"blocked_reason": "missing_explicit_source"},
        )

    unit_cost = _estimated_cost(context.settings, request)
    reserved_cost, attempts = _quality_retry_reservation(context.settings, request, unit_cost)
    return _decision(
        request,
        index=index,
        kind="generate",
        reason="No explicit, approved, or cached media satisfied this request.",
        clip_id=clip_id,
        source_path=None,
        provider=_provider_for_kind(context.settings, request.kind),
        estimated_cost=reserved_cost,
        metadata={
            "force_regenerate": force_regenerate,
            "generation_attempt_cost": unit_cost,
            "generation_attempt_reservation": attempts,
            **({"continuity_stale": True} if continuity_stale else {}),
        },
    )


def _quality_retry_reservation(
    settings: dict[str, Any], request: AssetRequest, unit_cost: float | None
) -> tuple[float | None, int]:
    """Reserve all eligible retry attempts before a paid shot is approved."""
    if (
        unit_cost is None
        or request.kind != "image"
        or request.purpose != "shot"
        or request.metadata.get("stage") != "visual"
    ):
        return unit_cost, 1
    generation = settings.get("generation")
    image = generation.get("image") if isinstance(generation, dict) else None
    gate = image.get("quality_gate") if isinstance(image, dict) else None
    gate = gate if isinstance(gate, dict) else {}
    if gate.get("enabled", True) is False:
        return unit_cost, 1
    retries = gate.get("max_retries", 2)
    retries = retries if isinstance(retries, int) and not isinstance(retries, bool) else 2
    attempts = max(1, retries + 1)
    return round(unit_cost * attempts, 4), attempts

def _decision(
    request: AssetRequest,
    *,
    index: int,
    kind: str,
    reason: str,
    clip_id: str | None,
    source_path: str | None,
    provider: str | None = None,
    estimated_cost: float | None = None,
    metadata: dict[str, Any] | None = None,
) -> AssetDecision:
    request_metadata = {
        key: request.metadata[key]
        for key in ("stage", "publish_thumbnail", "concept_id")
        if key in request.metadata
    }
    merged_metadata = {**request_metadata, **(metadata or {})}
    return AssetDecision(
        decision_id=f"asset-decision-{index:03d}",
        request_id=request.request_id,
        kind=kind,  # type: ignore[arg-type]
        asset_kind=request.kind,
        reason=reason,
        scene_id=request.scene_id,
        clip_id=clip_id,
        source_path=source_path,
        provider=provider,
        estimated_cost=estimated_cost,
        metadata=merged_metadata,
    )

def _request_with_decision(request: AssetRequest, decision: AssetDecision) -> AssetRequest:
    metadata = {
        **request.metadata,
        "asset_decision_id": decision.decision_id,
        "asset_decision_kind": decision.kind,
        "asset_decision_reason": decision.reason,
        "asset_decision_estimated_cost": decision.estimated_cost,
    }
    if decision.source_path and decision.kind == "import":
        metadata["source_path"] = decision.source_path
    if decision.kind == "blocked":
        metadata["blocked"] = True
        metadata["blocked_reason"] = decision.metadata.get("blocked_reason", decision.reason)
    return replace(request, metadata=metadata)

def _asset_ref_available(context: PipelineContext, asset) -> bool:
    path = Path(asset.path)
    if not path.is_absolute():
        path = context.project.root / path
    return path.exists() and path.stat().st_size > 0

def _asset_satisfies_reference_requirements(request: AssetRequest, asset: Any) -> bool:
    reference_count = len(_request_reference_images(request))
    if reference_count <= 0:
        return True
    metadata = getattr(asset, "metadata", {}) or {}
    asset_reference_count = _int_value(metadata.get("reference_image_count") or metadata.get("reference_count"))
    if asset_reference_count < reference_count:
        return False
    return metadata.get("reference_model_used") is True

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

def _explicit_source_path(request: AssetRequest) -> str | None:
    for key in ("source_path", "local_path", "image_path", "video_path"):
        value = request.metadata.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None

def _expected_cached_path(context: PipelineContext, request: AssetRequest) -> Path:
    suffix = _fallback_suffix(request)
    return context.cache.asset_artifact(request.kind, f"{request.request_id}{suffix}")

def _fallback_suffix(request: AssetRequest) -> str:
    if request.kind == "image":
        return ".png"
    if request.kind == "video":
        return ".placeholder.txt"
    if request.kind in {"music", "sfx", "voiceover"}:
        return ".placeholder.txt"
    return ".json"

def _decision_safety_review(decisions: list[AssetDecision]) -> dict[str, Any]:
    missing_reason_ids = tuple(decision.decision_id for decision in decisions if not str(decision.reason or "").strip())
    paid_generation = tuple(decision.decision_id for decision in decisions if decision.kind == "generate" and (decision.estimated_cost or 0.0) > 0)
    free_generation = tuple(decision.decision_id for decision in decisions if decision.kind == "generate" and not (decision.estimated_cost or 0.0) > 0)
    imported = tuple(decision.decision_id for decision in decisions if decision.kind == "import")
    blocked = tuple(decision.decision_id for decision in decisions if decision.kind == "blocked")
    return {
        "status": "passed" if not missing_reason_ids else "needs_attention",
        "missing_reason_ids": missing_reason_ids,
        "paid_generation_count": len(paid_generation),
        "free_generation_count": len(free_generation),
        "import_count": len(imported),
        "blocked_count": len(blocked),
        "cost_risk": "paid_generation" if paid_generation else "none",
    }

def _force_regenerate_enabled(settings: dict[str, Any], request: AssetRequest | None = None) -> bool:
    if request is not None and request.metadata.get("force_regenerate") is True:
        return True
    value = settings.get("force_regenerate_assets") or settings.get("force_regenerate")
    if isinstance(value, bool):
        return value
    if isinstance(value, (list, tuple)) and request is not None:
        return request.request_id in value
    return False

def _provider_for_kind(settings: dict[str, Any], kind: str) -> str | None:
    generation = settings.get("generation")
    if not isinstance(generation, dict):
        return None
    section = generation.get(kind)
    if not isinstance(section, dict) and kind in {"image", "video"}:
        section = generation.get("visual")
    if isinstance(section, dict):
        provider = section.get("provider")
        return str(provider) if provider else None
    return None

def _decision_counts(decisions: list[AssetDecision]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for decision in decisions:
        counts[decision.kind] = counts.get(decision.kind, 0) + 1
    return counts


def _decision_summary(decisions: list[AssetDecision]) -> tuple[dict[str, Any], ...]:
    return tuple(
        {
            "decision_id": decision.decision_id,
            "request_id": decision.request_id,
            "kind": decision.kind,
            "asset_kind": decision.asset_kind,
            "reason": decision.reason,
            "source_path": decision.source_path,
            "estimated_cost": decision.estimated_cost,
            "provider": decision.provider,
        }
        for decision in decisions
    )
