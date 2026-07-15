from __future__ import annotations

from dataclasses import dataclass

from obify.agents import AgentRegistry
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.quality.publisher import build_publish_package_model


@dataclass(frozen=True)
class UploadPackageStage:
    """Plan the copy-ready upload package before media preparation."""

    agents: AgentRegistry | None = None
    name: str = "upload_package"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.episode is None or state.script is None or not state.scenes:
            return state
        package = build_publish_package_model(context, state, agents=self.agents, stage_name=self.name)
        return state.with_publish_package(package).with_artifact(
            "upload_package",
            {
                "stage": self.name,
                "manifest_path": "cache/plans/publish-package.json",
                "title": package.title,
                "thumbnail_concept_count": len(package.thumbnail_concepts),
                "publisher_status": package.metadata.get("publisher_status"),
                "strategy_opportunity_id": package.metadata.get(
                    "strategy_opportunity_id"
                ),
            },
        )
