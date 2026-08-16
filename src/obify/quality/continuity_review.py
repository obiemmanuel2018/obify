"""Multimodal character-reference and generated-shot continuity review."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol

from obify.agents import AgentInput, AgentMedia, AgentRegistry, validated_intent
from obify.domain import (
    AssetRef,
    AssetRequest,
    CharacterProfile,
    ContinuityQualityDecision,
)


class ContinuityReviewer(Protocol):
    name: str

    def review_reference(
        self,
        profile: CharacterProfile,
        reference_path: str,
        *,
        comparison_paths: tuple[str, ...] = (),
        attempt: int = 1,
    ) -> ContinuityQualityDecision: ...

    def review_shot(
        self,
        request: AssetRequest,
        asset: AssetRef,
        *,
        reference_paths: tuple[str, ...],
        attempt: int = 1,
    ) -> ContinuityQualityDecision: ...


@dataclass(frozen=True)
class UnavailableContinuityReviewer:
    name: str = "unavailable"

    def review_reference(
        self,
        profile: CharacterProfile,
        reference_path: str,
        *,
        comparison_paths: tuple[str, ...] = (),
        attempt: int = 1,
    ) -> ContinuityQualityDecision:
        return ContinuityQualityDecision(
            subject_id=reference_path,
            subject_kind="reference",
            status="needs_human_review",
            reason="No multimodal continuity reviewer is configured.",
            character_ids=(profile.character_id,),
            attempt=attempt,
        )

    def review_shot(
        self,
        request: AssetRequest,
        asset: AssetRef,
        *,
        reference_paths: tuple[str, ...],
        attempt: int = 1,
    ) -> ContinuityQualityDecision:
        return ContinuityQualityDecision(
            subject_id=asset.asset_id,
            subject_kind="shot",
            status="needs_human_review",
            reason="No multimodal continuity reviewer is configured.",
            character_ids=tuple(request.metadata.get("character_ids") or ()),
            attempt=attempt,
        )


@dataclass(frozen=True)
class AgentContinuityReviewer:
    agents: AgentRegistry
    name: str = "continuity_reviewer_agent"

    def review_reference(
        self,
        profile: CharacterProfile,
        reference_path: str,
        *,
        comparison_paths: tuple[str, ...] = (),
        attempt: int = 1,
    ) -> ContinuityQualityDecision:
        media = (
            AgentMedia(kind="image", path=reference_path, label=f"candidate:{profile.character_id}"),
            *tuple(
                AgentMedia(kind="image", path=path, label=f"comparison:{Path(path).stem}")
                for path in comparison_paths
                if Path(path).is_file()
            ),
        )
        return self._run(
            subject_id=reference_path,
            subject_kind="reference",
            character_ids=(profile.character_id,),
            attempt=attempt,
            media=media,
            context={
                "review_kind": "character_reference",
                "character_id": profile.character_id,
                "entity_type": profile.entity_type,
                "description": profile.description,
                "identity_spec": asdict(profile.identity_spec) if profile.identity_spec else None,
                "comparison_character_reference_count": len(comparison_paths),
            },
        )

    def review_shot(
        self,
        request: AssetRequest,
        asset: AssetRef,
        *,
        reference_paths: tuple[str, ...],
        attempt: int = 1,
    ) -> ContinuityQualityDecision:
        if asset.kind != "image":
            return ContinuityQualityDecision(
                subject_id=asset.asset_id,
                subject_kind="shot",
                status="needs_human_review",
                reason=(
                    "The continuity reviewer requires a still image; extract and attach "
                    "a representative frame before approving this video asset."
                ),
                character_ids=tuple(request.metadata.get("character_ids") or ()),
                attempt=attempt,
                metadata={"reviewer": self.name, "unsupported_media_kind": asset.kind},
            )
        media = (
            AgentMedia(kind="image", path=asset.path, label=f"generated-shot:{asset.asset_id}"),
            *tuple(
                AgentMedia(kind="image", path=path, label=f"canonical-reference:{Path(path).stem}")
                for path in reference_paths
                if Path(path).is_file()
            ),
        )
        return self._run(
            subject_id=asset.asset_id,
            subject_kind="shot",
            character_ids=tuple(request.metadata.get("character_ids") or ()),
            attempt=attempt,
            media=media,
            context={
                "review_kind": "generated_shot",
                "asset_id": asset.asset_id,
                "prompt": request.prompt,
                "cast": request.metadata.get("cast", ()),
                "character_reference_images": request.metadata.get(
                    "character_reference_images", {}
                ),
                "look_reference_images": request.metadata.get("look_reference_images", {}),
                "reference_manifest": request.metadata.get("reference_manifest", ()),
                "ensemble_profiles": request.metadata.get("ensemble_profiles", ()),
            },
        )

    def _run(
        self,
        *,
        subject_id: str,
        subject_kind: str,
        character_ids: tuple[str, ...],
        attempt: int,
        media: tuple[AgentMedia, ...],
        context: dict,
    ) -> ContinuityQualityDecision:
        agent = self.agents.get("continuity_reviewer")
        if agent is None:
            return ContinuityQualityDecision(
                subject_id=subject_id,
                subject_kind=subject_kind,  # type: ignore[arg-type]
                status="needs_human_review",
                reason="No multimodal continuity reviewer is configured.",
                character_ids=character_ids,
                attempt=attempt,
                metadata={"reviewer": "unavailable", "media_count": len(media)},
            )
        result = agent.run(
            AgentInput(
                role="continuity_reviewer",
                task=(
                    "Review a canonical character reference."
                    if subject_kind == "reference"
                    else "Review a generated shot for character continuity."
                ),
                context=context,
                constraints=(
                    "inspect every attached image",
                    "approve only when identity and continuity are visually verifiable",
                    "detect duplicate crowd faces and named-identity leakage",
                    "return a concrete repair_prompt for retry",
                ),
                media=media,
            )
        )
        intent = validated_intent(
            result, role="continuity_reviewer", required_keys=("status", "reason")
        )
        checks = {
            "character_checks": intent.get("character_checks", ()),
            "same_identity_across_angles": intent.get("same_identity_across_angles"),
            "distinct_from_other_characters": intent.get("distinct_from_other_characters"),
            "ensemble_diversity_ok": intent.get("ensemble_diversity_ok"),
            "malformed_reference": intent.get("malformed_reference", False),
        }
        return ContinuityQualityDecision(
            subject_id=subject_id,
            subject_kind=subject_kind,  # type: ignore[arg-type]
            status=str(intent["status"]),  # type: ignore[arg-type]
            reason=str(intent["reason"]),
            character_ids=character_ids,
            repair_prompt=(
                str(intent["repair_prompt"]).strip() if intent.get("repair_prompt") else None
            ),
            attempt=attempt,
            checks=checks,
            metadata={"reviewer": self.name, "media_count": len(media)},
        )
