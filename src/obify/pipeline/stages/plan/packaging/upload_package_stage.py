from __future__ import annotations

from dataclasses import dataclass, replace

from obify.agents import AgentRegistry
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.quality.opportunity_release import build_opportunity_release_report
from obify.quality.packaging import build_packaging_candidates
from obify.quality.packaging_promise import build_packaging_to_promise_report
from obify.quality.packaging_cache import packaging_fingerprint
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
        package = build_packaging_candidates(context, state, package, agents=self.agents)
        package = replace(
            package,
            metadata={
                **package.metadata,
                "packaging_fingerprint": packaging_fingerprint(context, state),
                "packaging_cache_status": "miss",
            },
        )
        updated = state.with_publish_package(package)
        validation = build_packaging_to_promise_report(updated)
        validation_path = context.cache.plan_artifact(
            "packaging-to-promise-validation"
        )
        context.manifests.write_json(validation_path, validation)
        package = replace(
            package,
            metadata={
                **package.metadata,
                "packaging_promise_status": validation["status"],
                "packaging_promise_ready": validation["ready"],
                "packaging_promise_score": validation["score"],
                "packaging_promise_validation_path": context.project.relative_path(
                    validation_path
                ),
            },
        )
        updated = updated.with_publish_package(package)
        release = build_opportunity_release_report(updated)
        release_path = context.cache.plan_artifact("opportunity-release-gate")
        context.manifests.write_json(release_path, release)
        package = replace(
            package,
            metadata={
                **package.metadata,
                "opportunity_release_status": release["status"],
                "opportunity_release_ready": release["ready"],
                "opportunity_release_score": release["score"],
                "opportunity_release_gate_path": context.project.relative_path(
                    release_path
                ),
            },
        )
        return updated.with_publish_package(package).with_artifact(
            "opportunity_release_gate",
            release,
        ).with_artifact(
            "packaging_to_promise_validation",
            validation,
        ).with_artifact(
            "upload_package",
            {
                "stage": self.name,
                "manifest_path": "cache/plans/publish-package.json",
                "title": package.title,
                "thumbnail_concept_count": len(package.thumbnail_concepts),
                "publisher_status": package.metadata.get("publisher_status"),
                "packaging_promise_status": validation["status"],
                "packaging_promise_ready": validation["ready"],
                "packaging_promise_score": validation["score"],
                "opportunity_release_status": release["status"],
                "opportunity_release_ready": release["ready"],
                "opportunity_release_score": release["score"],
                "strategy_opportunity_id": package.metadata.get(
                    "strategy_opportunity_id"
                ),
            },
        )
