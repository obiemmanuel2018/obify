from __future__ import annotations

from dataclasses import dataclass

from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.quality.continuity_proof import build_continuity_proof_report


@dataclass(frozen=True)
class ResearchDispositionStage:
    """Record why a plan legitimately has no research dossier."""

    name: str = "research_disposition"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        brief = state.production_brief
        if brief is None or brief.research_need != "none" or state.research is not None:
            return state
        artifact = {
            "status": "not_required",
            "reason": "production_brief_research_need_none",
        }
        context.manifests.write_json(context.cache.plan_artifact("research-not-required"), artifact)
        return state.with_artifact("research_not_required", artifact)


class ContinuityDeliveryError(RuntimeError):
    """Raised when media was not delivered with required identity references."""


@dataclass(frozen=True)
class ContinuityDeliveryProofStage:
    """Refresh binding-only continuity proof after asset generation."""

    name: str = "continuity_delivery"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        proof = build_continuity_proof_report(state, project_root=context.project.root)
        context.manifests.write_json(context.cache.plan_artifact("continuity-proof"), proof)
        if proof.get("status") == "blocked":
            codes = ", ".join(str(issue.get("code")) for issue in proof.get("issues", ()))
            raise ContinuityDeliveryError(
                f"Character continuity delivery proof failed: {codes or 'unknown error'}."
            )
        return state.with_artifact("continuity_proof", proof)
