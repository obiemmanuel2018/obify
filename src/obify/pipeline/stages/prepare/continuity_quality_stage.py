"""Review generated shots against canonical character references and repair failures."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace

from obify.domain import (
    AssetPlan,
    AssetRef,
    AssetRequest,
    ContinuityQualityDecision,
    ContinuityQualityPlan,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.stages.prepare.asset_stage import AssetProvider, PlaceholderAssetProvider
from obify.pipeline.state import PipelineState
from obify.quality.continuity_proof import build_continuity_proof_report
from obify.quality.continuity_review import (
    ContinuityReviewer,
    UnavailableContinuityReviewer,
)


class ContinuityQualityError(RuntimeError):
    """Raised when generated character continuity remains unverified."""


@dataclass(frozen=True)
class ContinuityQualityStage:
    provider: AssetProvider = PlaceholderAssetProvider()
    reviewer: ContinuityReviewer = UnavailableContinuityReviewer()
    enabled: bool = True
    enforce: bool = True
    max_repair_attempts: int = 1
    name: str = "continuity_quality"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if not self.enabled:
            return state.with_continuity_quality(
                ContinuityQualityPlan(status="disabled", metadata={"enabled": False})
            )
        if state.assets is None:
            plan = ContinuityQualityPlan(status="ready", metadata={"asset_count": 0})
            return state.with_continuity_quality(plan)
        requests = {request.request_id: request for request in state.assets.requests}
        working_assets = list(state.assets.assets)
        decisions: list[ContinuityQualityDecision] = []
        selected: dict[str, str] = {}
        blocked: list[str] = []
        previous_by_moment: dict[str, str] = {}
        for index, asset in enumerate(tuple(working_assets)):
            if asset.kind not in {"image", "video"}:
                continue
            request = requests.get(asset.asset_id)
            if request is None or not _requires_review(request):
                continue
            references = tuple(request.metadata.get("required_reference_images") or ())
            moment_id = _moment_id(request)
            if moment_id and moment_id in previous_by_moment:
                references = (*references, previous_by_moment[moment_id])
            review_asset = _absolute_asset(context, asset)
            review_references = _absolute_paths(context, references)
            decision = self.reviewer.review_shot(
                request,
                review_asset,
                reference_paths=review_references,
                attempt=1,
            )
            decisions.append(decision)
            selected_asset = asset
            if decision.status == "retry" and self.max_repair_attempts > 0:
                selected_asset, repaired = self._repair(
                    context,
                    request,
                    decision=decision,
                    attempt=1,
                    reference_paths=review_references,
                )
                decisions.append(repaired)
                decision = repaired
            if decision.status != "approved":
                blocked.append(asset.asset_id)
                continue
            if selected_asset.path != asset.path:
                selected[asset.asset_id] = selected_asset.path
                working_assets[index] = replace(
                    selected_asset,
                    asset_id=asset.asset_id,
                    metadata={
                        **selected_asset.metadata,
                        "root_asset_id": asset.asset_id,
                        "continuity_repair_selected": True,
                    },
                )
            if moment_id:
                previous_by_moment[moment_id] = working_assets[index].path
        plan = ContinuityQualityPlan(
            decisions=tuple(decisions),
            selected_asset_ids=selected,
            status="blocked" if blocked else "ready",
            metadata={
                "enabled": True,
                "enforced": self.enforce,
                "reviewer": self.reviewer.name,
                "review_count": len(decisions),
                "blocked_asset_ids": tuple(blocked),
                "repair_selection_count": len(selected),
            },
        )
        asset_plan = AssetPlan(
            requests=state.assets.requests,
            assets=tuple(working_assets),
            metadata={
                **state.assets.metadata,
                "continuity_selected_asset_paths": selected,
            },
        )
        updated = state.with_assets(asset_plan).with_continuity_quality(plan)
        proof = build_continuity_proof_report(updated)
        context.manifests.write_json(
            context.cache.plan_artifact("continuity-quality-plan"), plan
        )
        context.manifests.write_json(
            context.cache.plan_artifact("continuity-proof"), proof
        )
        updated = updated.with_artifact("continuity_quality", asdict(plan)).with_artifact(
            "continuity_proof", proof
        )
        if blocked and self.enforce:
            raise ContinuityQualityError(
                "Generated shot continuity blocked: " + ", ".join(blocked)
            )
        return updated

    def _repair(
        self,
        context: PipelineContext,
        request: AssetRequest,
        *,
        decision: ContinuityQualityDecision,
        attempt: int,
        reference_paths: tuple[str, ...],
    ):
        repair_request = AssetRequest(
            request_id=f"{request.request_id}--continuity-repair-{attempt:02d}",
            kind=request.kind,
            scene_id=request.scene_id,
            beat_id=request.beat_id,
            script_segment_id=request.script_segment_id,
            duration_sec=request.duration_sec,
            style_tags=request.style_tags,
            required=request.required,
            prompt=(
                "Regenerate this shot from scratch while preserving the supplied canonical "
                "character references. "
                + (request.prompt or "")
                + " Continuity repair requirement: "
                + (decision.repair_prompt or decision.reason)
                + " Do not clone faces or leak a named identity into anonymous background people."
            ),
            metadata={
                **request.metadata,
                "stage": "continuity_quality",
                "root_request_id": request.request_id,
                "continuity_repair_attempt": attempt,
                "required_reference_images": reference_paths,
                "same_moment_reference_image": (
                    reference_paths[-1]
                    if len(reference_paths)
                    > len(request.metadata.get("required_reference_images") or ())
                    else None
                ),
            },
        )
        suffix = self.provider.output_suffix(repair_request)
        output = context.cache.asset_artifact(
            request.kind,
            f"{repair_request.request_id}{suffix}",
        )
        repaired_asset = self.provider.generate(repair_request, output)
        repaired = self.reviewer.review_shot(
            repair_request,
            _absolute_asset(context, repaired_asset),
            reference_paths=_absolute_paths(
                context,
                tuple(repair_request.metadata.get("required_reference_images") or ()),
            ),
            attempt=attempt + 1,
        )
        repaired = replace(
            repaired,
            subject_id=request.request_id,
            metadata={
                **repaired.metadata,
                "repair_request_id": repair_request.request_id,
                "selected_asset_id": repaired_asset.asset_id,
                "selected_asset_path": repaired_asset.path,
            },
        )
        return repaired_asset, repaired


def _requires_review(request: AssetRequest) -> bool:
    cast = request.metadata.get("cast")
    if isinstance(cast, (list, tuple)) and cast:
        return any(
            isinstance(item, dict)
            and (
                item.get("entity_type") == "anonymous_ensemble"
                or item.get("continuity_mode") != "off"
            )
            for item in cast
        )
    return bool(
        request.metadata.get("character_ids")
        or request.metadata.get("ensemble_profiles")
    )


def _moment_id(request: AssetRequest) -> str | None:
    cast = request.metadata.get("cast")
    if not isinstance(cast, (list, tuple)):
        return None
    values = {
        str(item.get("moment_id")).strip()
        for item in cast
        if isinstance(item, dict) and item.get("moment_id")
    }
    return next(iter(values)) if len(values) == 1 else None


def _absolute_asset(context: PipelineContext, asset: AssetRef) -> AssetRef:
    return replace(asset, path=context.project.resolve(asset.path).as_posix())


def _absolute_paths(context: PipelineContext, paths: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(
        context.project.resolve(str(path)).as_posix()
        for path in paths
        if str(path).strip()
    )
