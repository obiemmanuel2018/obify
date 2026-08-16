from __future__ import annotations

import time
from collections.abc import Iterable
from dataclasses import replace
from typing import Protocol, runtime_checkable

from obify.pipeline.context import PipelineContext
from obify.pipeline.persistence import PipelineStatePersistence
from obify.pipeline.progress import NullProgressReporter, ProgressReporter
from obify.pipeline.stage_cache import (
    stage_cache_fingerprint,
    stamp_stage_cache_metadata,
    try_reuse_cached_stage,
)
from obify.pipeline.state import PipelineState
from obify.quality.agent_compliance import (
    build_agent_compliance_report,
    write_agent_compliance_report,
)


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


class CacheMaterializingPipelineStage(PipelineStage, Protocol):
    """Optional stage extension for restoring file side effects after cache reuse."""

    def materialize_cached_outputs(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        """Rewrite any output files implied by a cached state."""


class PipelineOrchestrator:
    """Small stage runner; real creative logic belongs inside stages."""

    def __init__(
        self,
        stages: Iterable[PipelineStage],
        *,
        persist_state: bool = True,
        progress: ProgressReporter | None = None,
        progress_label: str = "run",
        prune_missing_plans: bool = True,
    ):
        self.stages = tuple(stages)
        self.persistence = PipelineStatePersistence(enabled=persist_state)
        self.progress = progress or NullProgressReporter()
        self.progress_label = progress_label
        self.prune_missing_plans = prune_missing_plans

    def run(self, context: PipelineContext, state: PipelineState | None = None) -> PipelineState:
        if context.progress is not self.progress:
            context = replace(context, progress=self.progress)
        current = state or PipelineState()
        self.progress.run_started(context, tuple(stage.name for stage in self.stages), label=self.progress_label)
        for index, stage in enumerate(self.stages, start=1):
            stage_started = time.perf_counter()
            self.progress.stage_started(stage.name, index=index, total=len(self.stages))
            input_fingerprint = _stage_cache_fingerprint(stage, context, current)
            try:
                current, reused = try_reuse_cached_stage(
                    context,
                    current,
                    stage_name=stage.name,
                    input_fingerprint=input_fingerprint,
                )
                if reused:
                    materialize_cached_outputs = getattr(stage, "materialize_cached_outputs", None)
                    if callable(materialize_cached_outputs):
                        current = materialize_cached_outputs(context, current)
                else:
                    current = stage.run(context, current)
                    current = stamp_stage_cache_metadata(
                        current,
                        stage_name=stage.name,
                        input_fingerprint=input_fingerprint,
                    )
                compliance_report = build_agent_compliance_report(current)
                if compliance_report["audited_call_count"]:
                    current = current.with_artifact(
                        "agent_compliance", compliance_report
                    )
                    if current.publish_package is not None:
                        current = current.with_publish_package(
                            replace(
                                current.publish_package,
                                metadata={
                                    **current.publish_package.metadata,
                                    "agent_compliance": compliance_report,
                                },
                            )
                        )
                    write_agent_compliance_report(context, compliance_report)
                self.persistence.persist(
                    context,
                    current,
                    stage_name=stage.name,
                    prune_missing_plans=self.prune_missing_plans and not reused,
                )
            except Exception as exc:
                self.progress.stage_failed(
                    stage.name,
                    duration_sec=time.perf_counter() - stage_started,
                    error=exc,
                )
                raise
            self.progress.stage_finished(
                stage.name,
                duration_sec=time.perf_counter() - stage_started,
                cached=reused,
            )
        self.progress.run_finished(context)
        return current


def _stage_cache_fingerprint(stage: PipelineStage, context: PipelineContext, state: PipelineState) -> str | None:
    fingerprint = getattr(stage, "cache_fingerprint", None)
    if callable(fingerprint):
        return fingerprint(context, state)
    return stage_cache_fingerprint(context, state, stage.name)
