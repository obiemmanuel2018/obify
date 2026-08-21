from __future__ import annotations

from dataclasses import dataclass

from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.shared.creative_brief import (
    CREATIVE_BRIEF_ARTIFACT,
    CREATIVE_BRIEF_PLAN,
    build_pipeline_creative_briefs,
    creative_brief_artifact_payload,
)
from obify.pipeline.contracts.state import PipelineState


@dataclass(frozen=True)
class AgentCreativeBriefStage:
    """Persist the resolved creative authority before any production agent runs."""

    name: str = "agent_creative_brief"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        payload = creative_brief_artifact_payload(build_pipeline_creative_briefs(context, state))
        context.manifests.write_json(context.cache.plan_artifact(CREATIVE_BRIEF_PLAN), payload)
        return state.with_artifact(CREATIVE_BRIEF_ARTIFACT, payload)
