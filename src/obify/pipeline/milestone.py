from __future__ import annotations

from dataclasses import dataclass

from obify.pipeline.context import PipelineContext
from obify.pipeline.execution import execute_pipeline_stage
from obify.pipeline.orchestrator import PipelineStage
from obify.pipeline.persistence import PipelineStatePersistence
from obify.pipeline.state import PipelineState


@dataclass(frozen=True)
class MilestoneStage:
    """One creator-visible milestone composed from cacheable internal steps."""

    name: str
    steps: tuple[PipelineStage, ...]
    persist_substeps: bool = True
    reuse_substep_cache: bool = False

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        current = state
        persistence = PipelineStatePersistence(enabled=self.persist_substeps)
        for step in self.steps:
            current, reused = execute_pipeline_stage(
                step,
                context,
                current,
                allow_cache=self.reuse_substep_cache,
            )
            persistence.persist(
                context,
                current,
                stage_name=step.name,
                prune_missing_plans=not reused,
            )
        return current
