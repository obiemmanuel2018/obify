from __future__ import annotations

from dataclasses import dataclass

from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.quality.evidence_binder import build_evidence_binder_report


@dataclass(frozen=True)
class EvidenceBinderStage:
    """Persist source/script proof after research handoff repair."""

    name: str = "evidence_binder"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        report = build_evidence_binder_report(state)
        context.manifests.write_json(context.cache.plan_artifact("evidence-binder"), report)
        return state.with_artifact("evidence_binder", report)
