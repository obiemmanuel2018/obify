"""Generate canonical look, location, and prop anchors before ordinary shots."""

from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
from pathlib import Path
from typing import Any

from obify.characters import load_character_registry
from obify.domain import (
    AssetDecisionPlan,
    AssetPlan,
    ProductionAnchor,
    ProductionAnchorPlan,
    ShotCard,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.stage_activity import emit_stage_activity
from obify.pipeline.state import PipelineState
from obify.pipeline.stages.prepare.asset_stage import AssetProvider, PlaceholderAssetProvider
from obify.pipeline.stages.prepare.visual_production_stage import VisualProductionError
from obify.quality.production_cost import (
    FORECAST_ARTIFACT,
    FORECAST_PLAN,
    build_production_cost_forecast,
)
from obify.quality.reference_validation import (
    character_reference_image_is_valid,
    validate_character_reference_image,
)


@dataclass(frozen=True)
class ProductionAnchorStage:
    """Materialize the balanced production-anchor plan in dependency order."""

    provider: AssetProvider = PlaceholderAssetProvider()
    name: str = "production_anchors"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        visual_plan = state.visual_plan
        if visual_plan is None:
            raise VisualProductionError(
                "production anchor plan is required before continuity binding"
            )
        registry = load_character_registry(context.project.root, context.settings.get("characters"))
        profiles = {profile.character_id: profile for profile in registry.characters}
        planned_anchors, skipped_anchor_ids = _eligible_anchors(
            visual_plan.anchors.anchors,
            profiles=profiles,
        )
        previous = {item.anchor_id: item for item in planned_anchors}
        ready: dict[str, ProductionAnchor] = {}
        changed_shot_ids: set[str] = set()

        for anchor in planned_anchors:
            old = previous.get(anchor.anchor_id)
            if anchor.kind == "character":
                materialized = _character_anchor(anchor, profiles, context=context)
            else:
                materialized = _generated_anchor(
                    context,
                    anchor,
                    ready=ready,
                    provider=self.provider,
                )
            ready[anchor.anchor_id] = materialized
            if (
                old is None
                or old.path != materialized.path
                or old.fingerprint != materialized.fingerprint
            ):
                changed_shot_ids.update(materialized.required_by_shot_ids)

        anchors = tuple(ready[item.anchor_id] for item in planned_anchors)
        shots = tuple(
            replace(
                shot,
                required_anchor_ids=tuple(
                    anchor_id
                    for anchor_id in shot.required_anchor_ids
                    if anchor_id not in skipped_anchor_ids
                ),
            )
            for shot in visual_plan.shots
        )
        updated_visual_plan = replace(
            visual_plan,
            shots=shots,
            anchors=ProductionAnchorPlan(
                anchors=anchors,
                metadata={
                    **visual_plan.anchors.metadata,
                    "status": "ready",
                    "ready_count": len(anchors),
                    "provider": getattr(self.provider, "name", type(self.provider).__name__),
                    "skipped_non_identity_anchor_ids": tuple(sorted(skipped_anchor_ids)),
                },
            ),
            metadata={**visual_plan.metadata, "production_anchors_ready": True},
        )
        updated = _synchronize_request_anchor_ids(
            state.with_visual_plan(updated_visual_plan),
            shots,
        ).with_artifact(
            "production_anchors",
            {
                "status": "ready",
                "anchor_count": len(anchors),
                "changed_shot_ids": tuple(sorted(changed_shot_ids)),
                "skipped_non_identity_anchor_ids": tuple(sorted(skipped_anchor_ids)),
            },
        )
        context.manifests.write_json(
            context.cache.plan_artifact("production-anchor-plan"),
            updated_visual_plan.anchors,
        )
        if changed_shot_ids:
            updated = _invalidate_dependent_shots(updated, changed_shot_ids)
        forecast = build_production_cost_forecast(
            context,
            updated,
            plan_cost=(
                updated.artifacts.get("plan_cost")
                if isinstance(updated.artifacts.get("plan_cost"), dict)
                else None
            ),
        )
        context.manifests.write_json(context.cache.plan_artifact(FORECAST_PLAN), forecast)
        return updated.with_artifact(FORECAST_ARTIFACT, forecast)


def _synchronize_request_anchor_ids(
    state: PipelineState,
    shots: tuple[ShotCard, ...],
) -> PipelineState:
    """Keep request dependencies identical to the sanitized shot-card dependencies."""

    if state.assets is None:
        return state
    anchor_ids_by_shot = {shot.shot_id: shot.required_anchor_ids for shot in shots}
    requests = []
    changed = False
    for request in state.assets.requests:
        shot_id = str(request.metadata.get("shot_id") or "").strip()
        anchor_ids = anchor_ids_by_shot.get(shot_id)
        if anchor_ids is None:
            requests.append(request)
            continue
        current_ids = tuple(request.metadata.get("planned_anchor_ids") or ())
        if current_ids == anchor_ids:
            requests.append(request)
            continue
        requests.append(
            replace(
                request,
                metadata={**request.metadata, "planned_anchor_ids": anchor_ids},
            )
        )
        changed = True
    if not changed:
        return state
    return state.with_assets(
        AssetPlan(
            requests=tuple(requests),
            assets=state.assets.assets,
            metadata=state.assets.metadata,
        )
    )


def _eligible_anchors(
    anchors: tuple[ProductionAnchor, ...],
    *,
    profiles: dict[str, Any],
) -> tuple[tuple[ProductionAnchor, ...], set[str]]:
    anchor_ids = {anchor.anchor_id for anchor in anchors}
    skipped = {
        anchor.anchor_id
        for anchor in anchors
        if anchor.kind == "character"
        and not _profile_uses_identity_anchor(profiles.get(anchor.subject_id))
    }
    # Cached plans can contain a dependent look/prop whose prerequisite was never planned.
    # Treat an absent dependency exactly like a rejected dependency, then cascade the removal.
    skipped.update(
        anchor.anchor_id
        for anchor in anchors
        if any(dependency_id not in anchor_ids for dependency_id in anchor.dependency_ids)
    )
    while True:
        dependent = {
            anchor.anchor_id
            for anchor in anchors
            if anchor.anchor_id not in skipped
            and any(dependency_id in skipped for dependency_id in anchor.dependency_ids)
        }
        if not dependent:
            break
        skipped.update(dependent)
    return tuple(anchor for anchor in anchors if anchor.anchor_id not in skipped), skipped


def _profile_uses_identity_anchor(profile: Any) -> bool:
    if profile is None:
        return False
    return profile.entity_type not in {"anonymous_ensemble", "generic_extra"} and (
        profile.lock != "none"
        and profile.scope != "generic"
        and profile.status in {"ready", "approved"}
    )


def _character_anchor(
    anchor: ProductionAnchor,
    profiles: dict[str, Any],
    *,
    context: PipelineContext,
) -> ProductionAnchor:
    profile = profiles.get(anchor.subject_id)
    if profile is None or profile.status != "ready":
        raise VisualProductionError(
            f"{anchor.anchor_id} requires a ready canonical character profile"
        )
    style = str(anchor.metadata.get("reference_style") or "")
    reference = next(
        (
            item
            for item in profile.references
            if str(item.metadata.get("reference_style") or "") == style
            and _valid_path(context, item.path)
        ),
        None,
    )
    if reference is None:
        index = {"portrait": 0, "three-quarter": 1, "full-body": 2}.get(style, 0)
        candidates = tuple(path for path in profile.reference_images if _valid_path(context, path))
        if index >= len(candidates):
            raise VisualProductionError(
                f"{anchor.anchor_id} is missing its technically valid {style} reference"
            )
        path = candidates[index]
        provider = profile.source
        model = None
        fingerprint = hashlib.sha256(
            f"{anchor.anchor_id}|{profile.version}|{path}".encode("utf-8")
        ).hexdigest()
    else:
        path = reference.path
        provider = reference.provider
        model = reference.model
        fingerprint = reference.fingerprint
    return replace(
        anchor,
        path=path,
        fingerprint=fingerprint,
        status="ready",
        revision=max(1, profile.version),
        provider=provider,
        model=model,
    )


def _generated_anchor(
    context: PipelineContext,
    anchor: ProductionAnchor,
    *,
    ready: dict[str, ProductionAnchor],
    provider: AssetProvider,
) -> ProductionAnchor:
    dependency_paths = tuple(
        item.path
        for dependency_id in anchor.dependency_ids
        if (item := ready.get(dependency_id)) is not None and item.path is not None
    )
    if len(dependency_paths) != len(anchor.dependency_ids):
        missing = tuple(
            item for item in anchor.dependency_ids if item not in ready or not ready[item].path
        )
        raise VisualProductionError(
            f"{anchor.anchor_id} has unresolved dependencies: {', '.join(missing)}"
        )
    fingerprint = _anchor_fingerprint(
        context,
        anchor,
        dependency_paths=dependency_paths,
        provider=provider,
    )
    old_path = _resolved_path(context, anchor.path) if anchor.path else None
    current = (
        anchor.path is not None
        and anchor.fingerprint == fingerprint
        and old_path is not None
        and character_reference_image_is_valid(old_path)
    )
    revision = anchor.revision
    if current:
        return anchor
    if anchor.path is not None:
        revision += 1
    request = _anchor_request(
        anchor,
        dependency_paths=dependency_paths,
        fingerprint=fingerprint,
    )
    suffix = provider.output_suffix(request)
    output_path = context.cache.asset_artifact(
        "anchors",
        f"{anchor.kind}/{anchor.subject_id}/reference-r{revision}-{fingerprint[:12]}{suffix}",
    )
    cached_path = (
        output_path
        if character_reference_image_is_valid(output_path)
        else _existing_anchor_candidate(output_path.parent, suffix=suffix)
    )
    if cached_path is not None:
        output_path = cached_path
        emit_stage_activity(
            context,
            stage="production_anchors",
            action="reusing production anchor",
            subject=anchor.anchor_id,
            prefix="Production Anchors",
        )
    else:
        emit_stage_activity(
            context,
            stage="production_anchors",
            action="generating production anchor",
            subject=anchor.anchor_id,
            prefix="Production Anchors",
        )
        asset = provider.generate(request, output_path)
        delivered = tuple(asset.metadata.get("required_reference_images_delivered") or ())
        if dependency_paths and delivered != dependency_paths:
            raise VisualProductionError(
                f"{anchor.anchor_id}: provider did not report delivery of every "
                "required production-anchor dependency"
            )
        output_path = _resolved_path(context, asset.path)
    validate_character_reference_image(output_path)
    return replace(
        anchor,
        path=output_path.as_posix(),
        fingerprint=fingerprint,
        status="ready",
        revision=revision,
        provider=getattr(provider, "name", type(provider).__name__),
        model=getattr(provider, "model", None),
        metadata={
            **anchor.metadata,
            "dependency_paths": dependency_paths,
            "technical_validation": "passed",
        },
    )


def _existing_anchor_candidate(directory: Path, *, suffix: str) -> Path | None:
    candidates = sorted(
        directory.glob(f"reference-r*{suffix}"),
        key=lambda path: path.stat().st_mtime_ns,
        reverse=True,
    )
    return next(
        (path for path in candidates if character_reference_image_is_valid(path)),
        None,
    )


def _anchor_request(
    anchor: ProductionAnchor,
    *,
    dependency_paths: tuple[str, ...],
    fingerprint: str,
):
    from obify.domain import AssetRequest

    return AssetRequest(
        request_id=f"production-anchor-{anchor.anchor_id}",
        kind="image",
        prompt=anchor.prompt,
        required=True,
        metadata={
            "stage": "production_anchors",
            "production_anchor": True,
            "anchor_id": anchor.anchor_id,
            "anchor_kind": anchor.kind,
            "reference_images": dependency_paths,
            "required_reference_images": dependency_paths,
            "reference_fingerprint": fingerprint,
        },
    )


def _anchor_fingerprint(
    context: PipelineContext,
    anchor: ProductionAnchor,
    *,
    dependency_paths: tuple[str, ...],
    provider: AssetProvider,
) -> str:
    dependencies = []
    for path in dependency_paths:
        resolved = _resolved_path(context, path)
        stat = resolved.stat()
        dependencies.append((path, stat.st_size, stat.st_mtime_ns))
    payload = {
        "schema": "production-anchor-v1",
        "anchor_id": anchor.anchor_id,
        "kind": anchor.kind,
        "subject_id": anchor.subject_id,
        "prompt": anchor.prompt,
        "dependencies": dependencies,
        "visual_identity": context.settings.get("visual_identity"),
        "provider": getattr(provider, "name", type(provider).__name__),
    }
    encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _invalidate_dependent_shots(state: PipelineState, changed_shot_ids: set[str]) -> PipelineState:
    request_ids = (
        {
            request.request_id
            for request in state.assets.requests
            if request.metadata.get("shot_id") in changed_shot_ids
        }
        if state.assets is not None
        else set()
    )
    assets = (
        AssetPlan(
            requests=state.assets.requests,
            assets=tuple(
                asset for asset in state.assets.assets if asset.asset_id not in request_ids
            ),
            metadata=state.assets.metadata,
        )
        if state.assets is not None
        else None
    )
    decisions = (
        AssetDecisionPlan(
            decisions=tuple(
                item
                for item in state.asset_decisions.decisions
                if item.request_id not in request_ids
            ),
            metadata=state.asset_decisions.metadata,
        )
        if state.asset_decisions is not None
        else None
    )
    return replace(
        state,
        assets=assets,
        asset_decisions=decisions,
        continuity=None,
        motion=None,
        render=None,
        assembly=None,
        review=None,
        approval=None,
    )


def _valid_path(context: PipelineContext, path: str) -> bool:
    return character_reference_image_is_valid(_resolved_path(context, path))


def _resolved_path(context: PipelineContext, path: str | Path) -> Path:
    value = Path(path)
    return value if value.is_absolute() else context.project.root / value
