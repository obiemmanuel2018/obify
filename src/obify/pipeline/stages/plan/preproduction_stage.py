from __future__ import annotations

from dataclasses import dataclass

from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.quality.preproduction import (
    CHECKPOINT_ARTIFACT,
    CHECKPOINT_PLAN,
    build_preproduction_checkpoint,
    require_preproduction_approval,
)
from obify.quality.production_cost import (
    FORECAST_ARTIFACT,
    FORECAST_PLAN,
    build_production_cost_forecast,
)


@dataclass(frozen=True)
class PreProductionCheckpointStage:
    """Create the creator decision artifact after planning and packaging."""

    name: str = "preproduction_checkpoint"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        forecast = build_production_cost_forecast(
            context,
            state,
            plan_cost=state.artifacts.get("plan_cost", {}),
        )
        context.manifests.write_json(context.cache.plan_artifact(FORECAST_PLAN), forecast)
        state = state.with_artifact(FORECAST_ARTIFACT, forecast)
        checkpoint = build_preproduction_checkpoint(context, state)
        context.manifests.write_json(
            context.cache.plan_artifact(CHECKPOINT_PLAN),
            checkpoint,
        )
        return state.with_artifact(CHECKPOINT_ARTIFACT, checkpoint)


@dataclass(frozen=True)
class PreProductionApprovalStage:
    """Stop selected-opportunity production until creator approval is current."""

    name: str = "preproduction_approval"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        return require_preproduction_approval(context, state)
