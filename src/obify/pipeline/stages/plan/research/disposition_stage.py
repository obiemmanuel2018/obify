"""Research-disposition stage for plans that require no external research."""

from __future__ import annotations

from dataclasses import dataclass

from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState


@dataclass(frozen=True)
class ResearchDispositionStage:
    """Record why a plan legitimately has no research dossier."""

    name: str = "research_disposition"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        brief = state.production_brief
        if brief is None or brief.research_need != "none" or state.research is not None:
            return state
        artifact = {"status": "not_required", "reason": "production_brief_research_need_none"}
        context.manifests.write_json(context.cache.plan_artifact("research-not-required"), artifact)
        return state.with_artifact("research_not_required", artifact)
