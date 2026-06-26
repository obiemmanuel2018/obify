"""Visual review contracts; vision-capable reviewers plug in behind this boundary."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from obify.agents import AgentContractError, AgentInput, AgentRegistry, validated_intent
from obify.domain import AssetRef, AssetRequest, VisualQualityDecision


class VisualQualityReviewer(Protocol):
    name: str

    def review(self, request: AssetRequest | None, asset: AssetRef) -> VisualQualityDecision:
        """Return an auditable quality decision for one generated visual asset."""


@dataclass(frozen=True)
class MetadataVisualQualityReviewer:
    """Safe default: never invent semantic visual confidence without a vision model."""

    name: str = "metadata"

    def review(self, request: AssetRequest | None, asset: AssetRef) -> VisualQualityDecision:
        explicit = asset.metadata.get("visual_quality")
        if isinstance(explicit, dict):
            status = explicit.get("status")
            if status in {"approved", "retry", "blocked", "needs_human_review"}:
                misses = explicit.get("hard_constraint_misses", ())
                return VisualQualityDecision(
                    asset_id=asset.asset_id,
                    status=status,
                    reason=str(explicit.get("reason") or "Explicit visual quality decision."),
                    repair_prompt=explicit.get("repair_prompt") if isinstance(explicit.get("repair_prompt"), str) else None,
                    hard_constraint_misses=tuple(str(item) for item in misses) if isinstance(misses, (list, tuple)) else (),
                    metadata={"source": self.name},
                )
        if asset.metadata.get("placeholder"):
            return VisualQualityDecision(
                asset_id=asset.asset_id,
                status="blocked",
                reason="Placeholder visual cannot satisfy production creative quality.",
                hard_constraint_misses=("production_media_required",),
                metadata={"source": self.name},
            )
        return VisualQualityDecision(
            asset_id=asset.asset_id,
            status="needs_human_review",
            reason="No vision-capable reviewer is configured to verify the generated visual against its brief.",
            metadata={"source": self.name, "request_present": request is not None},
        )


@dataclass(frozen=True)
class AgentVisualQualityReviewer:
    """Use a vision-capable quality reviewer agent when one is registered."""

    agents: AgentRegistry
    name: str = "quality_reviewer_agent"

    def review(self, request: AssetRequest | None, asset: AssetRef) -> VisualQualityDecision:
        result = self.agents.run(
            AgentInput(
                role="quality_reviewer",
                task="Review this generated visual against its production brief. Return a structured decision.",
                context={
                    "asset_id": asset.asset_id,
                    "asset_path": asset.path,
                    "asset_kind": asset.kind,
                    "prompt": request.prompt if request else None,
                    "scene_id": asset.scene_id,
                    "template_id": request.metadata.get("template_id") if request else None,
                    "template_composition_hints": request.metadata.get("template_composition_hints") if request else (),
                    "character_ids": request.metadata.get("character_ids") if request else (),
                },
                constraints=(
                    "inspect the referenced image, not only its prompt",
                    "check hard requirements and negative constraints",
                    "use approved only when the image fulfills the brief",
                    "use retry with a specific repair_prompt for a fixable miss",
                    "use blocked when a safe or factual constraint cannot be accepted",
                ),
            )
        )
        try:
            intent = validated_intent(result, role="quality_reviewer", required_keys=("status", "reason"))
        except AgentContractError as exc:
            return VisualQualityDecision(
                asset_id=asset.asset_id,
                status="needs_human_review",
                reason=str(exc),
                metadata={"source": self.name, "agent_messages": _messages(result)},
            )
        status = intent.get("status")
        if status not in {"approved", "retry", "blocked", "needs_human_review"}:
            return VisualQualityDecision(
                asset_id=asset.asset_id,
                status="needs_human_review",
                reason="Quality reviewer did not return a valid visual decision.",
                metadata={"source": self.name, "agent_messages": _messages(result)},
            )
        misses = intent.get("hard_constraint_misses", ())
        return VisualQualityDecision(
            asset_id=asset.asset_id,
            status=status,
            reason=str(intent.get("reason") or "Quality reviewer returned no reason."),
            repair_prompt=str(intent["repair_prompt"]).strip() if intent.get("repair_prompt") else None,
            hard_constraint_misses=tuple(str(item) for item in misses) if isinstance(misses, (list, tuple)) else (),
            metadata={"source": self.name, "confidence": result.confidence, "agent_messages": _messages(result)},
        )


def _messages(result) -> tuple[dict[str, str | None], ...]:
    return tuple({"level": item.level, "code": item.code, "message": item.message} for item in result.messages)
