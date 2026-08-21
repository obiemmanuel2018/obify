from __future__ import annotations

from dataclasses import dataclass

from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.quality.production_gate import require_production_gate, write_production_gate


@dataclass(frozen=True)
class ProductionGateStage:
    """Build and persist the automatic readiness gate."""

    name: str = "production_gate"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        return write_production_gate(context, state)


@dataclass(frozen=True)
class ProductionGateEnforcementStage:
    """Block automatic production until every required readiness check passes."""

    name: str = "production_gate_enforcement"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        return require_production_gate(context, state)