"""Persist creative-quality decisions before rendering consumes visual assets."""

from __future__ import annotations

from dataclasses import dataclass

from obify.domain import VisualQualityDecision, VisualQualityPlan
from obify.pipeline.context import PipelineContext
from obify.pipeline.stage_cache import (
    STAGE_INPUT_ATTRS,
    stage_cache_enabled,
    state_attrs_stage_cache_fingerprint,
    value_matches_stage_cache,
)
from obify.pipeline.state import PipelineState
from obify.quality.visual_review import MetadataVisualQualityReviewer, VisualQualityReviewer


class VisualQualityError(ValueError):
    """Raised when enforced creative quality has unresolved visual assets."""


@dataclass(frozen=True)
class VisualQualityStage:
    reviewer: VisualQualityReviewer = MetadataVisualQualityReviewer()
    enabled: bool = True
    enforce: bool = False
    name: str = "visual_quality"

    def cache_fingerprint(self, context: PipelineContext, state: PipelineState) -> str | None:
        return state_attrs_stage_cache_fingerprint(
            context,
            state,
            stage_name=self.name,
            input_attrs=STAGE_INPUT_ATTRS[self.name],
            extra={
                "reviewer": self.reviewer.name,
                "enabled": self.enabled,
                "enforce": self.enforce,
            },
        )

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        input_fingerprint = self.cache_fingerprint(context, state)
        if state.visual_quality is not None and (
            not stage_cache_enabled(context.settings)
            or value_matches_stage_cache(state.visual_quality, input_fingerprint=input_fingerprint)
        ):
            return state
        if not self.enabled:
            return state.with_visual_quality(
                VisualQualityPlan(
                    decisions=(),
                    metadata={
                        "enabled": False,
                        "asset_count": 0,
                        "approved_count": 0,
                        "needs_human_review_count": 0,
                        "retry_count": 0,
                        "blocked_count": 0,
                        "reviewer": "disabled",
                        "enforced": False,
                    },
                )
            )
        if state.assets is None:
            return state.with_visual_quality(VisualQualityPlan(metadata={"enabled": True, "asset_count": 0}))
        requests = {request.request_id: request for request in state.assets.requests}
        decisions = tuple(
            _review_asset(self.reviewer, requests.get(asset.asset_id), asset)
            for asset in state.assets.assets
            if asset.kind in {"image", "video"}
        )
        plan = VisualQualityPlan(
            decisions=decisions,
            metadata={
                "asset_count": len(decisions),
                "approved_count": sum(item.status == "approved" for item in decisions),
                "needs_human_review_count": sum(item.status == "needs_human_review" for item in decisions),
                "retry_count": sum(item.status == "retry" for item in decisions),
                "blocked_count": sum(item.status == "blocked" for item in decisions),
                "reviewer": self.reviewer.name,
                "enabled": True,
                "enforced": self.enforce,
            },
        )
        if self.enforce and any(item.status != "approved" for item in decisions):
            unresolved = ", ".join(item.asset_id for item in decisions if item.status != "approved")
            raise VisualQualityError(f"visual quality requires review or repair for: {unresolved}")
        return state.with_visual_quality(plan)


def _review_asset(reviewer: VisualQualityReviewer, request, asset) -> VisualQualityDecision:
    try:
        return reviewer.review(request, asset)
    except Exception as exc:
        return VisualQualityDecision(
            asset_id=asset.asset_id,
            status="needs_human_review",
            reason=f"Visual reviewer unavailable: {exc}",
            metadata={"reviewer": reviewer.name, "review_error": type(exc).__name__},
        )
