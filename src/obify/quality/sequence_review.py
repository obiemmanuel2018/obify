from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

from obify.agents import AgentInput, AgentMedia, AgentRegistry, validated_intent
from obify.domain import AssetRef, SequenceQualityDecision, SequenceShot


class SequenceReviewer(Protocol):
    name: str

    def review_transition(
        self,
        *,
        sequence_id: str,
        shot: SequenceShot,
        previous_asset: AssetRef,
        current_asset: AssetRef,
        reference_paths: tuple[str, ...] = (),
        attempt: int = 1,
    ) -> SequenceQualityDecision: ...


@dataclass(frozen=True)
class UnavailableSequenceReviewer:
    name: str = "unavailable"

    def review_transition(
        self,
        *,
        sequence_id: str,
        shot: SequenceShot,
        previous_asset: AssetRef,
        current_asset: AssetRef,
        reference_paths: tuple[str, ...] = (),
        attempt: int = 1,
    ) -> SequenceQualityDecision:
        return SequenceQualityDecision(
            sequence_id=sequence_id,
            from_request_id=previous_asset.asset_id,
            to_request_id=current_asset.asset_id,
            status="degraded",
            reason="No multimodal sequence reviewer is configured.",
            attempt=attempt,
            metadata={"reviewer": self.name},
        )


@dataclass(frozen=True)
class AgentSequenceReviewer:
    agents: AgentRegistry
    name: str = "sequence_reviewer_agent"

    def review_transition(
        self,
        *,
        sequence_id: str,
        shot: SequenceShot,
        previous_asset: AssetRef,
        current_asset: AssetRef,
        reference_paths: tuple[str, ...] = (),
        attempt: int = 1,
    ) -> SequenceQualityDecision:
        agent = self.agents.get("sequence_reviewer")
        if agent is None:
            return UnavailableSequenceReviewer().review_transition(
                sequence_id=sequence_id,
                shot=shot,
                previous_asset=previous_asset,
                current_asset=current_asset,
                reference_paths=reference_paths,
                attempt=attempt,
            )
        media = (
            AgentMedia(kind="image", path=previous_asset.path, label="previous-final-frame"),
            AgentMedia(kind="image", path=current_asset.path, label="current-frame"),
            *tuple(
                AgentMedia(kind="image", path=path, label=f"canonical-reference:{Path(path).stem}")
                for path in reference_paths
                if Path(path).is_file()
            ),
        )
        result = agent.run(
            AgentInput(
                role="sequence_reviewer",
                task="Review the visual continuity of this shot transition.",
                context={
                    "sequence_id": sequence_id,
                    "from_request_id": previous_asset.asset_id,
                    "to_request_id": current_asset.asset_id,
                    "shot_contract": asdict(shot),
                },
                constraints=(
                    "inspect every attached image",
                    "compare the previous final state to the current start state",
                    "verify identity, look, props, ownership, environment, lighting, geography, action causality, screen direction, and eyelines",
                    "detect object resets, teleportation, repeated actions, identity leakage, and cloned crowds",
                    "return concrete repair and safe bridge instructions when approval is not possible",
                ),
                media=media,
            )
        )
        intent = validated_intent(
            result, role="sequence_reviewer", required_keys=("status", "reason", "confidence")
        )
        checks = {
            key: intent.get(key)
            for key in (
                "identity_match",
                "look_match",
                "state_match",
                "environment_match",
                "action_causality_ok",
                "screen_direction_ok",
                "geography_ok",
                "object_state_ok",
                "ensemble_diversity_ok",
                "identity_leakage_detected",
            )
        }
        return SequenceQualityDecision(
            sequence_id=sequence_id,
            from_request_id=previous_asset.asset_id,
            to_request_id=current_asset.asset_id,
            status=str(intent["status"]),  # type: ignore[arg-type]
            reason=str(intent["reason"]),
            confidence=float(intent["confidence"]),
            repair_prompt=str(intent["repair_prompt"]).strip() if intent.get("repair_prompt") else None,
            bridge_prompt=str(intent["bridge_prompt"]).strip() if intent.get("bridge_prompt") else None,
            attempt=attempt,
            checks=checks,
            metadata={"reviewer": self.name, "media_count": len(media)},
        )
