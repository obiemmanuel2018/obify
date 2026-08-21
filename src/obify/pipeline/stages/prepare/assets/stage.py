from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

from obify.agents import AgentRegistry
from obify.domain import AssetRef, AssetRequest
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.observability.activity import emit_stage_activity
from obify.quality.packaging import review_rendered_packaging
from obify.quality.thumbnails import publish_package_with_thumbnail_assets
from obify.storage import ArtifactRef
from .cache import _asset_ref_available, _asset_with_decision, _cached_asset, _decisions_by_request, _relative_asset
from .events import _emit_asset_request_event, _imported_asset_count, _planned_asset_action, _placeholder_asset_count, _real_media_asset_count
from .imports import _import_asset
from .providers import AssetProvider, PlaceholderAssetProvider
from .validation import _inspect_image_asset, _is_output_same_aspect_reuse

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
        for asset in state.assets.assets:
            request = requests_by_id.get(asset.asset_id)
            if not _asset_ref_available(context, asset):
                unavailable_asset_count += 1
                continue
            inspected = _inspect_image_asset(
                context, request, asset, allow_stale_output_aspect=True
            )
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
                    reason=str(
                        request.metadata.get("asset_decision_reason") or "blocked_by_asset_decision"
                    ),
                )
                continue
            missing_dependencies = tuple(
                dependency
                for dependency in request.depends_on_request_ids
                if dependency not in available_assets_by_id
            )
            if missing_dependencies:
                raise RuntimeError(
                    f"{request.request_id}: missing character reference asset dependency(s): "
                    + ", ".join(missing_dependencies)
                )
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
                    else _cached_asset(context, request, output_path, provider=self.provider)
                )
                action = (
                    "import"
                    if imported_asset is not None
                    else "cache"
                    if cached_asset is not None
                    else "generate"
                )
                asset = (
                    imported_asset or cached_asset or self.provider.generate(request, output_path)
                )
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
            relative_asset = _relative_asset(
                context, _asset_with_decision(asset, decision, request)
            )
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
                "placeholder_asset_count": _placeholder_asset_count(
                    (*existing_assets, *generated_assets)
                ),
                "imported_asset_count": _imported_asset_count(
                    (*existing_assets, *generated_assets)
                ),
                "real_media_asset_count": _real_media_asset_count(
                    (*existing_assets, *generated_assets)
                ),
                "reused_cached_asset_count": sum(
                    1 for asset in generated_assets if asset.metadata.get("cached")
                ),
                "stale_asset_ref_count": stale_asset_count,
                "unavailable_asset_ref_count": unavailable_asset_count,
                "output_same_aspect_reused_asset_count": output_same_aspect_reused_asset_count,
                "output_aspect_stale_asset_count": output_aspect_stale_asset_count,
                "blocked_asset_request_count": sum(
                    1
                    for request in state.assets.requests
                    if request.metadata.get("asset_decision_kind") == "blocked"
                ),
                "asset_provider": self.provider.name,
                **_provider_metadata(self.provider),
            },
        )
        updated = updated.with_assets(plan)
        if stale_asset_count or generated_assets:
            updated = replace(
                updated,
                motion=None,
                render=None,
                assembly=None,
                review=None,
                approval=None,
            )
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


def _output_path(context: PipelineContext, request: AssetRequest, *, provider: AssetProvider) -> Path:
    if request.output_path:
        return context.project.resolve(request.output_path)
    from .imports import _import_source_path, _source_supported_for_kind

    source = _import_source_path(request)
    if (
        request.metadata.get("asset_decision_kind") == "import"
        and source is not None
        and _source_supported_for_kind(source, request.kind)
    ):
        return context.cache.asset_artifact(request.kind, f"{request.request_id}{source.suffix.lower()}")
    suffix = provider.output_suffix(request)
    return context.cache.asset_artifact(request.kind, f"{request.request_id}{suffix}")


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
