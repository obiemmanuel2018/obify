from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol, runtime_checkable

from obify.pipeline.context import PipelineContext
from obify.pipeline.persistence import PipelineStatePersistence
from obify.pipeline.stage_cache import (
    stage_cache_fingerprint,
    stamp_stage_cache_metadata,
    try_reuse_cached_stage,
)
from obify.pipeline.state import PipelineState


@runtime_checkable
class PipelineStage(Protocol):
    """Contract every v2 pipeline stage must follow."""

    name: str

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        """Run a stage and return the next immutable state."""


class CacheAwarePipelineStage(PipelineStage, Protocol):
    """Optional stage extension for fingerprints that include stage configuration."""

    def cache_fingerprint(self, context: PipelineContext, state: PipelineState) -> str | None:
        """Return a cache fingerprint for this stage and input state."""


class PipelineOrchestrator:
    """Small stage runner; real creative logic belongs inside stages."""

    def __init__(self, stages: Iterable[PipelineStage], *, persist_state: bool = True):
        self.stages = tuple(stages)
        self.persistence = PipelineStatePersistence(enabled=persist_state)

    def run(self, context: PipelineContext, state: PipelineState | None = None) -> PipelineState:
        current = state or PipelineState()
        for stage in self.stages:
            input_fingerprint = _stage_cache_fingerprint(stage, context, current)
            current, reused = try_reuse_cached_stage(
                context,
                current,
                stage_name=stage.name,
                input_fingerprint=input_fingerprint,
            )
            if not reused:
                current = stage.run(context, current)
                current = stamp_stage_cache_metadata(
                    current,
                    stage_name=stage.name,
                    input_fingerprint=input_fingerprint,
                )
            self.persistence.persist(context, current, stage_name=stage.name, prune_missing_plans=not reused)
        return current


def _stage_cache_fingerprint(stage: PipelineStage, context: PipelineContext, state: PipelineState) -> str | None:
    fingerprint = getattr(stage, "cache_fingerprint", None)
    if callable(fingerprint):
        return fingerprint(context, state)
    return stage_cache_fingerprint(context, state, stage.name)
