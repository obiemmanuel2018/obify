from __future__ import annotations

from dataclasses import replace
from typing import Protocol

from obify.pipeline.contracts.context import PipelineContext

from obify.pipeline.runtime.cache import (
    stage_cache_fingerprint,
    stamp_stage_cache_metadata,
    try_reuse_cached_stage,
)
from obify.pipeline.contracts.state import PipelineState
from obify.quality.agent_compliance import (
    build_agent_compliance_report,
    write_agent_compliance_report,
)


class ExecutablePipelineStage(Protocol):
    name: str

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState: ...


def execute_pipeline_stage(
    stage: ExecutablePipelineStage,
    context: PipelineContext,
    state: PipelineState,
    *,
    allow_cache: bool = True,
) -> tuple[PipelineState, bool]:
    """Execute or reuse one stage with the standard cache and compliance behavior."""

    fingerprint_method = getattr(stage, "cache_fingerprint", None)
    input_fingerprint = (
        fingerprint_method(context, state)
        if callable(fingerprint_method)
        else stage_cache_fingerprint(context, state, stage.name)
    )
    current, reused = (
        try_reuse_cached_stage(
            context,
            state,
            stage_name=stage.name,
            input_fingerprint=input_fingerprint,
        )
        if allow_cache
        else (state, False)
    )
    if reused:
        materialize = getattr(stage, "materialize_cached_outputs", None)
        if callable(materialize):
            current = materialize(context, current)
    else:
        current = stage.run(context, current)
        current = stamp_stage_cache_metadata(
            current,
            stage_name=stage.name,
            input_fingerprint=input_fingerprint,
        )
    compliance = build_agent_compliance_report(current)
    if compliance["audited_call_count"]:
        current = current.with_artifact("agent_compliance", compliance)
        if current.publish_package is not None:
            current = current.with_publish_package(
                replace(
                    current.publish_package,
                    metadata={
                        **current.publish_package.metadata,
                        "agent_compliance": compliance,
                    },
                )
            )
        write_agent_compliance_report(context, compliance)
    return current, reused
