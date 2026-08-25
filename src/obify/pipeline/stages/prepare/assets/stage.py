from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from shutil import copy2

from obify.agents import AgentRegistry
from obify.domain import AssetRef, AssetRequest
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.observability.activity import emit_stage_activity
from obify.quality.packaging import review_rendered_packaging
from obify.quality.thumbnails import publish_package_with_thumbnail_assets
from obify.storage import ArtifactRef
from .cache import _asset_ref_available, _asset_with_decision, _cached_asset, _decisions_by_request, _relative_asset
from .continuity import asset_matches_continuity, is_visual_image_request, resolve_visual_continuity
from .events import _emit_asset_request_event, _imported_asset_count, _planned_asset_action, _placeholder_asset_count, _real_media_asset_count
from .imports import _import_asset
from .providers import AssetProvider, PlaceholderAssetProvider
from .style import with_current_visual_style_locks
from .validation import _inspect_image_asset, _is_output_same_aspect_reuse
from .quality import (
    candidate_path,
    deterministic_visual_report,
    review_visual_candidate,
    visual_quality_gate_settings,
    write_human_review_queue,
)

@dataclass(frozen=True)
class AssetStage:
    """Resolve requested media into cached asset references."""

    provider: AssetProvider = PlaceholderAssetProvider()
    packaging_agents: AgentRegistry | None = None
    quality_agents: AgentRegistry | None = None
    name: str = "assets"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.assets is None or not state.assets.requests:
            return state

        assets, style_refreshed = with_current_visual_style_locks(context, state.assets)
        if style_refreshed:
            state = state.with_assets(assets)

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
        decisions_by_request = _decisions_by_request(state)
        generated_assets: list[AssetRef] = []
        executed_requests: list[AssetRequest] = []
        available_assets_by_id = dict(existing_assets_by_id)
        previous_visual_frames: dict[str, AssetRef] = {}
        accepted_visual_frames: list[AssetRef] = []
        quality_pending: list[str] = []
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
            continuity = None
            effective_request = request
            if is_visual_image_request(request):
                continuity = resolve_visual_continuity(
                    context,
                    request,
                    previous_frame=previous_visual_frames.get(request.scene_id or ""),
                    max_reference_images=_provider_reference_capacity(self.provider),
                )
                effective_request = continuity.request
            generation_fingerprint = (
                None
                if _planned_asset_action(effective_request) == "import"
                else _provider_generation_fingerprint(self.provider, effective_request)
            )
            existing_asset = existing_assets_by_id.get(request.request_id)
            continuity_stale = continuity is not None and (
                existing_asset is None or not asset_matches_continuity(existing_asset, continuity)
            )
            if (
                existing_asset is not None
                and is_visual_image_request(effective_request)
                and not _asset_is_quality_approved(existing_asset)
            ):
                quality_pending.append(request.request_id)
                _emit_asset_request_event(
                    context,
                    "asset_request_skipped",
                    effective_request,
                    index=index,
                    total=total_requests,
                    action="needs_human_review",
                    provider=self.provider.name,
                    asset=existing_asset,
                    reason="retained_quality_candidates_require_creator_decision",
                )
                continue
            if existing_asset is not None and (
                continuity is None or asset_matches_continuity(existing_asset, continuity)
            ) and _asset_matches_generation(existing_asset, generation_fingerprint):
                _emit_asset_request_event(
                    context,
                    "asset_request_skipped",
                    effective_request,
                    index=index,
                    total=total_requests,
                    action="reuse",
                    provider=self.provider.name,
                    asset=existing_asset,
                    reason="already_resolved",
                )
                _remember_previous_visual_frame(
                    context, effective_request, existing_asset, previous_visual_frames
                )
                if is_visual_image_request(effective_request) and _asset_is_quality_approved(existing_asset):
                    accepted_visual_frames.append(existing_asset)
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
                for dependency in effective_request.depends_on_request_ids
                if dependency not in available_assets_by_id
            )
            if missing_dependencies:
                raise RuntimeError(
                    f"{effective_request.request_id}: missing character reference asset dependency(s): "
                    + ", ".join(missing_dependencies)
                )
            output_path = _output_path(context, effective_request, provider=self.provider)
            planned_action = _planned_asset_action(effective_request)
            _emit_asset_request_event(
                context,
                "asset_request_started",
                effective_request,
                index=index,
                total=total_requests,
                action=planned_action,
                provider=self.provider.name,
                output_path=output_path,
                decision=decision,
            )
            try:
                imported_asset = _import_asset(context, effective_request, output_path, decision=decision)
                cached_asset = (
                    None
                    if (
                        imported_asset is not None
                        or (continuity_stale and getattr(decision, "kind", None) != "cache")
                        or (
                            generation_fingerprint is not None
                            and getattr(decision, "kind", None) != "cache"
                        )
                    )
                    else _cached_asset(context, effective_request, output_path, provider=self.provider)
                )
                if cached_asset is not None and generation_fingerprint is not None:
                    cached_asset = replace(
                        cached_asset,
                        metadata={
                            **cached_asset.metadata,
                            "image_generation_fingerprint": generation_fingerprint,
                        },
                    )
                action = (
                    "import"
                    if imported_asset is not None
                    else "cache"
                    if cached_asset is not None
                    else "generate"
                )
                if is_visual_image_request(effective_request) and imported_asset is None and cached_asset is None:
                    asset, reports = self._generate_accepted_visual(
                        context=context,
                        state=updated,
                        request=effective_request,
                        output_path=output_path,
                        accepted_frames=tuple(accepted_visual_frames),
                    )
                    if asset is None:
                        quality_pending.append(request.request_id)
                        report_path, sheet_path = write_human_review_queue(
                            context, effective_request, reports
                        )
                        failed = AssetRef(
                            asset_id=request.request_id,
                            kind="image",
                            path=reports[-1].candidate_path,
                            scene_id=request.scene_id,
                            beat_id=request.beat_id,
                            status="failed",
                            duration_sec=request.duration_sec,
                            metadata={
                                "visual_quality": reports[-1].to_metadata(),
                                "visual_quality_reports": tuple(report.to_metadata() for report in reports),
                                "visual_quality_review_path": context.project.relative_path(report_path),
                                "visual_quality_contact_sheet": context.project.relative_path(sheet_path),
                            },
                        )
                        generated_assets.append(failed)
                        continue
                else:
                    asset = imported_asset or cached_asset or self.provider.generate(effective_request, output_path)
                    asset = _inspect_image_asset(context, effective_request, asset)
                    if is_visual_image_request(effective_request) and (
                        imported_asset is not None or cached_asset is not None
                    ):
                        report = deterministic_visual_report(context, effective_request, asset)
                        asset = replace(
                            asset,
                            metadata={
                                **asset.metadata,
                                "visual_quality": report.to_metadata(),
                                "visual_quality_reports": (report.to_metadata(),),
                            },
                        )
                        if report.status != "approved":
                            quality_pending.append(request.request_id)
            except Exception as exc:
                _emit_asset_request_event(
                    context,
                    "asset_request_failed",
                    effective_request,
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
                context, _asset_with_decision(asset, decision, effective_request)
            )
            generated_assets.append(relative_asset)
            available_assets_by_id[request.request_id] = relative_asset
            _remember_previous_visual_frame(
                context, effective_request, relative_asset, previous_visual_frames
            )
            if is_visual_image_request(effective_request) and _asset_is_quality_approved(relative_asset):
                accepted_visual_frames.append(relative_asset)
            _emit_asset_request_event(
                context,
                "asset_request_finished",
                effective_request,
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
                "visual_quality_pending_request_ids": tuple(quality_pending),
                "visual_quality_status": "needs_human_review" if quality_pending else "approved",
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

    def _generate_accepted_visual(
        self,
        *,
        context: PipelineContext,
        state: PipelineState,
        request: AssetRequest,
        output_path: Path,
        accepted_frames: tuple[AssetRef, ...],
    ) -> tuple[AssetRef | None, tuple]:
        """Generate retained attempts until an image-level gate accepts a candidate."""
        policy = visual_quality_gate_settings(context.settings)
        # Thumbnails have their own packaging-level candidate review. Reusing the
        # shot-level gate here creates redundant candidates under assets/image/candidates.
        if not policy.enabled or _is_thumbnail_request(request):
            generated = self.provider.generate(request, output_path)
            return _inspect_image_asset(context, request, generated), ()
        reports = []
        effective_request = request
        suffix = self.provider.output_suffix(request)
        for attempt in range(1, policy.max_retries + 2):
            attempt_path = candidate_path(context, request, attempt, suffix)
            attempt_path.parent.mkdir(parents=True, exist_ok=True)
            candidate = self.provider.generate(effective_request, attempt_path)
            candidate = _inspect_image_asset(context, effective_request, candidate)
            report = review_visual_candidate(
                context=context,
                state=state,
                request=effective_request,
                candidate=candidate,
                attempt=attempt,
                accepted_frames=accepted_frames,
                agents=self.quality_agents or self.packaging_agents,
            )
            reports.append(report)
            if report.status == "approved":
                copy2(attempt_path, output_path)
                accepted = replace(
                    candidate,
                    path=output_path.as_posix(),
                    metadata={
                        **candidate.metadata,
                        "visual_quality": report.to_metadata(),
                        "visual_quality_reports": tuple(item.to_metadata() for item in reports),
                        "visual_quality_approved": True,
                    },
                )
                return _inspect_image_asset(context, effective_request, accepted), tuple(reports)
            if report.status != "retry" or attempt > policy.max_retries:
                break
            repair = report.retry_prompt or "Repair the stated visual-quality issue."
            effective_request = replace(
                effective_request,
                prompt=f"{effective_request.prompt or ''}\n\nQUALITY REVISION: {repair}",
                metadata={**effective_request.metadata, "quality_retry_attempt": attempt + 1},
            )
        return None, tuple(reports)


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


def _provider_generation_fingerprint(provider: object, request: AssetRequest) -> str | None:
    """Ask an image provider for its compiled request identity before reuse."""
    candidate = provider
    routed = getattr(provider, "providers", None)
    if request.kind == "image" and isinstance(routed, dict):
        candidate = routed.get("image", provider)
    image_provider = getattr(candidate, "image_provider", None)
    if request.kind == "image" and image_provider is not None:
        candidate = image_provider
    method = getattr(candidate, "generation_fingerprint", None)
    return method(request) if callable(method) else None


def _provider_reference_capacity(provider: object) -> int | None:
    candidate = provider
    routed = getattr(provider, "providers", None)
    if isinstance(routed, dict):
        candidate = routed.get("image", provider)
    image_provider = getattr(candidate, "image_provider", None)
    if image_provider is not None:
        candidate = image_provider
    method = getattr(candidate, "effective_reference_capacity", None)
    if callable(method):
        return method()
    value = getattr(candidate, "max_reference_images", None)
    return value if isinstance(value, int) else None


def _asset_matches_generation(asset: AssetRef, fingerprint: str | None) -> bool:
    if fingerprint is None:
        return True
    return asset.metadata.get("image_generation_fingerprint") == fingerprint


def _remember_previous_visual_frame(
    context: PipelineContext,
    request: AssetRequest,
    asset: AssetRef,
    frames: dict[str, AssetRef],
) -> None:
    if not is_visual_image_request(request):
        return
    scene_id = request.scene_id or ""
    if (
        asset.metadata.get("placeholder") is True
        or asset.metadata.get("imported") is True
        or not _asset_is_quality_approved(asset)
    ):
        frames.pop(scene_id, None)
        return
    path = context.project.resolve(asset.path)
    if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"} or not path.exists():
        frames.pop(scene_id, None)
        return
    frames[scene_id] = asset


def _asset_is_quality_approved(asset: AssetRef) -> bool:
    report = asset.metadata.get("visual_quality") if isinstance(asset.metadata, dict) else None
    # Legacy assets retain established behaviour; new gated assets must have an approval.
    return not isinstance(report, dict) or report.get("status") == "approved"


def _is_thumbnail_request(request: AssetRequest) -> bool:
    return request.metadata.get("publish_thumbnail") is True or request.metadata.get("stage") == "thumbnail"
