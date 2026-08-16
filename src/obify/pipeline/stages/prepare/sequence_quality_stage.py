from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from obify.domain import (
    AssetPlan,
    AssetRef,
    AssetRequest,
    FrameHandoff,
    SequenceQualityDecision,
    SequenceQualityPlan,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.pipeline.stages.prepare.asset_stage import AssetProvider, PlaceholderAssetProvider
from obify.quality.continuity_proof import build_continuity_proof_report
from obify.quality.sequence_review import SequenceReviewer, UnavailableSequenceReviewer


@dataclass(frozen=True)
class SequenceQualityStage:
    """Visually verify linked still boundaries and recover without blocking."""

    provider: AssetProvider = PlaceholderAssetProvider()
    reviewer: SequenceReviewer = UnavailableSequenceReviewer()
    name: str = "sequence_quality"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        enabled = _enabled(context.settings)
        if not enabled:
            return state.with_sequence_quality(SequenceQualityPlan(
                status="disabled", metadata={"enabled": False}
            ))
        if state.sequence_plan is None or state.assets is None:
            return state.with_sequence_quality(SequenceQualityPlan(
                status="ready", metadata={"enabled": True, "transition_count": 0}
            ))
        requests = {item.request_id: item for item in state.assets.requests}
        assets = list(state.assets.assets)
        assets_by_id = {item.asset_id: item for item in assets}
        decisions: list[SequenceQualityDecision] = []
        handoffs: list[FrameHandoff] = []
        selected: dict[str, str] = {}
        degraded = False
        shot_attempts = _attempts(context.settings, "shot_repair_attempts", 1)
        bridge_attempts = _attempts(context.settings, "bridge_fallback_attempts", 1)
        for sequence in state.sequence_plan.sequences:
            for shot in sequence.shots:
                if not shot.predecessor_request_id:
                    continue
                previous = assets_by_id.get(shot.predecessor_request_id)
                current = assets_by_id.get(shot.request_id)
                request = requests.get(shot.request_id)
                if previous is None or current is None or request is None:
                    degraded = True
                    decisions.append(SequenceQualityDecision(
                        sequence_id=sequence.sequence_id,
                        from_request_id=shot.predecessor_request_id,
                        to_request_id=shot.request_id,
                        status="degraded",
                        reason="A required sequence boundary asset is missing.",
                    ))
                    handoffs.append(FrameHandoff(
                        sequence_id=sequence.sequence_id,
                        from_request_id=shot.predecessor_request_id,
                        to_request_id=shot.request_id,
                        dropped=True,
                        fallback_reason="missing_boundary_asset",
                        fingerprint=shot.fingerprint,
                    ))
                    continue
                previous = _absolute_asset(context, previous)
                current = _absolute_asset(context, current)
                references = _absolute_references(context, request)
                decision = self.reviewer.review_transition(
                    sequence_id=sequence.sequence_id,
                    shot=shot,
                    previous_asset=previous,
                    current_asset=current,
                    reference_paths=references,
                    attempt=1,
                )
                decisions.append(decision)
                selected_asset = current
                if decision.status == "retry" and shot_attempts:
                    selected_asset, repaired = self._regenerate(
                        context, request, previous, decision, attempt=1, bridge=False
                    )
                    decisions.append(repaired)
                    decision = repaired
                if decision.status != "approved" and bridge_attempts:
                    selected_asset, bridged = self._regenerate(
                        context, request, previous, decision, attempt=1, bridge=True
                    )
                    decisions.append(bridged)
                    decision = bridged
                if selected_asset.path != current.path:
                    relative = replace(
                        selected_asset,
                        asset_id=shot.request_id,
                        path=context.project.relative_path(Path(selected_asset.path)),
                        metadata={
                            **selected_asset.metadata,
                            "root_asset_id": shot.request_id,
                            "sequence_repair_selected": True,
                        },
                    )
                    for index, asset in enumerate(assets):
                        if asset.asset_id == shot.request_id:
                            assets[index] = relative
                            break
                    assets_by_id[shot.request_id] = relative
                    selected[shot.request_id] = relative.path
                if decision.status != "approved":
                    degraded = True
                handoffs.append(FrameHandoff(
                    sequence_id=sequence.sequence_id,
                    from_request_id=shot.predecessor_request_id,
                    to_request_id=shot.request_id,
                    intended_path=previous.path,
                    selected_path=str(request.metadata.get("sequence_handoff_path") or previous.path),
                    delivered=bool(
                        current.metadata.get("sequence_reference_images_delivered")
                        or request.metadata.get("sequence_handoff_delivered")
                    ),
                    dropped=not bool(
                        current.metadata.get("sequence_reference_images_delivered")
                        or request.metadata.get("sequence_handoff_delivered")
                    ),
                    fingerprint=shot.fingerprint,
                    fallback_reason=request.metadata.get("sequence_handoff_fallback_reason"),
                ))
        plan = SequenceQualityPlan(
            decisions=tuple(decisions),
            handoffs=tuple(handoffs),
            selected_asset_paths=selected,
            status="degraded" if degraded else "ready",
            metadata={
                "enabled": True,
                "enforced": False,
                "reviewer": self.reviewer.name,
                "transition_count": len(handoffs),
                "decision_count": len(decisions),
                "degraded_transition_count": sum(item.status == "degraded" for item in decisions),
                "repair_selection_count": len(selected),
            },
        )
        updated_assets = AssetPlan(
            requests=state.assets.requests,
            assets=tuple(assets),
            metadata={**state.assets.metadata, "sequence_selected_asset_paths": selected},
        )
        updated = (
            state.with_assets(updated_assets)
            .with_sequence_quality(plan)
            .with_artifact("sequence_quality", asdict(plan))
        )
        proof = build_continuity_proof_report(updated)
        context.manifests.write_json(context.cache.plan_artifact("sequence-quality-plan"), plan)
        context.manifests.write_json(context.cache.plan_artifact("continuity-proof"), proof)
        return updated.with_artifact("continuity_proof", proof)

    def _regenerate(
        self,
        context: PipelineContext,
        request: AssetRequest,
        previous: AssetRef,
        decision: SequenceQualityDecision,
        *,
        attempt: int,
        bridge: bool,
    ) -> tuple[AssetRef, SequenceQualityDecision]:
        kind = "bridge" if bridge else "repair"
        instruction = (
            decision.bridge_prompt
            if bridge
            else decision.repair_prompt
        ) or decision.reason
        repair_request = replace(
            request,
            request_id=f"{request.request_id}--sequence-{kind}-{attempt:02d}",
            prompt=(
                (request.prompt or "")
                + f"\n\n## Sequence {kind.title()}\n{instruction}\n"
                + "Use the previous approved frame as continuity context. Preserve all canonical character references."
            ),
            metadata={
                **request.metadata,
                "root_request_id": request.request_id,
                "sequence_repair_attempt": attempt,
                "sequence_bridge_fallback": bridge,
                "sequence_reference_images": (previous.path,),
                "reference_images": tuple(dict.fromkeys((
                    *tuple(request.metadata.get("reference_images") or ()),
                    previous.path,
                ))),
            },
        )
        suffix = self.provider.output_suffix(repair_request)
        output = context.cache.asset_artifact(
            request.kind, f"{repair_request.request_id}{suffix}"
        )
        asset = self.provider.generate(repair_request, output)
        reviewed = self.reviewer.review_transition(
            sequence_id=str(request.metadata.get("sequence_id") or ""),
            shot=_shot_from_request(repair_request),
            previous_asset=previous,
            current_asset=asset,
            reference_paths=_absolute_references(context, repair_request),
            attempt=attempt + 1,
        )
        if bridge and reviewed.status != "approved":
            reviewed = replace(reviewed, status="degraded")
        return asset, replace(
            reviewed,
            to_request_id=request.request_id,
            metadata={
                **reviewed.metadata,
                "repair_request_id": repair_request.request_id,
                "bridge": bridge,
                "selected_asset_path": asset.path,
            },
        )


def _shot_from_request(request: AssetRequest):
    from obify.domain import ContinuityStateSnapshot, SequenceShot

    return SequenceShot(
        clip_id=str(request.metadata.get("clip_id") or request.beat_id or request.request_id),
        request_id=request.request_id,
        order=int(request.metadata.get("sequence_order") or 0),
        predecessor_clip_id=request.metadata.get("sequence_predecessor_clip_id"),
        predecessor_request_id=request.metadata.get("sequence_predecessor_request_id"),
        action_delta=request.metadata.get("sequence_action_delta"),
        start_state=ContinuityStateSnapshot(**_state_payload(request.metadata.get("sequence_start_state"))),
        end_state=ContinuityStateSnapshot(**_state_payload(request.metadata.get("sequence_end_state"))),
        handoff_required=bool(request.metadata.get("sequence_handoff_required")),
        fingerprint=request.metadata.get("sequence_fingerprint"),
    )


def _state_payload(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    allowed = {
        "characters", "wardrobe", "physical_condition", "props", "environment",
        "lighting", "geography", "metadata"
    }
    return {key: item for key, item in value.items() if key in allowed}


def _enabled(settings: dict[str, Any]) -> bool:
    quality = settings.get("quality")
    quality = quality if isinstance(quality, dict) else {}
    raw = quality.get("sequence_continuity")
    raw = raw if isinstance(raw, dict) else {}
    return raw.get("enabled", True) is not False


def _attempts(settings: dict[str, Any], name: str, default: int) -> int:
    quality = settings.get("quality")
    quality = quality if isinstance(quality, dict) else {}
    raw = quality.get("sequence_continuity")
    raw = raw if isinstance(raw, dict) else {}
    try:
        return max(0, int(raw.get(name, default)))
    except (TypeError, ValueError):
        return default


def _absolute_asset(context: PipelineContext, asset: AssetRef) -> AssetRef:
    return replace(asset, path=context.project.resolve(asset.path).as_posix())


def _absolute_references(
    context: PipelineContext, request: AssetRequest
) -> tuple[str, ...]:
    raw = request.metadata.get("required_reference_images") or ()
    if isinstance(raw, str):
        raw = (raw,)
    return tuple(
        context.project.resolve(str(path)).as_posix()
        for path in raw
        if str(path).strip()
    )
