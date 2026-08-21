from __future__ import annotations

from dataclasses import dataclass

from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.quality.evidence_binder import build_evidence_binder_report


@dataclass(frozen=True)
class EvidenceBinderStage:
    """Persist source/script proof after research handoff repair."""

    name: str = "evidence_binder"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        report = build_evidence_binder_report(state)
        requirement_coverage = report.get("selected_requirement_coverage")
        context.manifests.write_json(context.cache.plan_artifact("evidence-binder"), report)
        if isinstance(requirement_coverage, dict):
            context.manifests.write_json(
                context.cache.plan_artifact("research-to-script-requirement-coverage"),
                requirement_coverage,
            )
        updated = state.with_artifact("evidence_binder", report)
        if isinstance(requirement_coverage, dict):
            updated = updated.with_artifact(
                "research_to_script_requirement_coverage",
                requirement_coverage,
            )
        return updated
