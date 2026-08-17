"""Visually verify and repair character references before continuity binding."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from pathlib import Path

from obify.characters import character_registry_to_config, load_character_registry
from obify.domain import (
    AssetRequest,
    CharacterReference,
    CharacterRegistry,
    ContinuityQualityDecision,
    ContinuityQualityPlan,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.stages.prepare.asset_stage import AssetProvider, PlaceholderAssetProvider
from obify.pipeline.stages.prepare.character_reference_stage import (
    _visual_identity_reference_prompt,
)
from obify.pipeline.state import PipelineState
from obify.quality.continuity_review import (
    ContinuityReviewer,
    UnavailableContinuityReviewer,
)


class CharacterReferenceQualityError(RuntimeError):
    """Raised when required identity references cannot be visually trusted."""


@dataclass(frozen=True)
class CharacterReferenceQualityStage:
    provider: AssetProvider = PlaceholderAssetProvider()
    reviewer: ContinuityReviewer = UnavailableContinuityReviewer()
    enabled: bool = True
    enforce: bool = True
    max_repair_attempts: int = 1
    name: str = "character_reference_quality"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if not self.enabled:
            plan = ContinuityQualityPlan(status="disabled", metadata={"enabled": False})
            return state.with_character_reference_quality(plan)
        registry = load_character_registry(
            context.project.root, context.settings.get("characters")
        )
        active_ids = _active_character_ids(state)
        decisions: list[ContinuityQualityDecision] = []
        approved_comparisons: list[str] = []
        updated_profiles = []
        blocked: list[str] = []
        for profile in registry.characters:
            if (
                profile.character_id not in active_ids
                or profile.entity_type in {"anonymous_ensemble", "generic_extra"}
                or profile.lock == "none"
            ):
                updated_profiles.append(profile)
                continue
            if not profile.reference_images:
                blocked.append(profile.character_id)
                decisions.append(
                    ContinuityQualityDecision(
                        subject_id=profile.character_id,
                        subject_kind="reference",
                        status="blocked",
                        reason="Continuity-managed identity has no reference candidate.",
                        character_ids=(profile.character_id,),
                    )
                )
                updated_profiles.append(replace(profile, status="needs_reference"))
                continue
            selected_paths: list[str] = []
            selected_references: list[CharacterReference] = []
            profile_failed = False
            for index, path in enumerate(profile.reference_images, start=1):
                decision = self.reviewer.review_reference(
                    profile,
                    path,
                    comparison_paths=tuple(approved_comparisons),
                    attempt=1,
                )
                decisions.append(decision)
                selected_path = path
                if decision.status == "retry" and self.max_repair_attempts > 0:
                    selected_path, decision = self._repair(
                        context,
                        profile,
                        index=index,
                        decision=decision,
                        comparison_paths=tuple(approved_comparisons),
                    )
                    decisions.append(decision)
                if decision.status != "approved":
                    profile_failed = True
                    continue
                selected_paths.append(selected_path)
                approved_comparisons.append(selected_path)
                existing = next(
                    (
                        item
                        for item in profile.references
                        if Path(item.path).resolve() == Path(path).resolve()
                    ),
                    None,
                )
                selected_references.append(
                    replace(existing, path=selected_path, status="ready")
                    if existing is not None
                    else CharacterReference(
                        reference_id=f"{profile.character_id}-identity-{index:02d}",
                        character_id=profile.character_id,
                        path=selected_path,
                        status="ready",
                    )
                )
            if profile_failed or len(selected_paths) < profile.reference_count:
                blocked.append(profile.character_id)
                updated_profiles.append(
                    replace(
                        profile,
                        status="rejected",
                        approved=False,
                        reference_images=tuple(selected_paths),
                        references=tuple(selected_references),
                    )
                )
            else:
                updated_profiles.append(
                    replace(
                        profile,
                        status="ready",
                        approved=True,
                        reference_images=tuple(selected_paths),
                        references=tuple(selected_references),
                    )
                )
        updated = CharacterRegistry(characters=tuple(updated_profiles))
        context.settings["characters"] = character_registry_to_config(updated)["characters"]
        plan = ContinuityQualityPlan(
            decisions=tuple(decisions),
            status="blocked" if blocked else "ready",
            metadata={
                "enabled": True,
                "enforced": self.enforce,
                "reviewer": self.reviewer.name,
                "blocked_character_ids": tuple(dict.fromkeys(blocked)),
                "reference_review_count": len(decisions),
            },
        )
        context.manifests.write_json(
            context.cache.plan_artifact("character-reference-quality-plan"), plan
        )
        context.manifests.write_json(
            context.cache.plan_artifact("character-reference-plan"),
            {
                "characters": updated.characters,
                "metadata": {
                    "schema_version": 2,
                    "quality_status": plan.status,
                },
            },
        )
        result = state.with_character_reference_quality(plan).with_artifact(
            "character_reference_quality", asdict(plan)
        )
        if blocked and self.enforce:
            raise CharacterReferenceQualityError(
                "Character reference quality blocked: " + ", ".join(dict.fromkeys(blocked))
            )
        return result

    def _repair(
        self,
        context: PipelineContext,
        profile,
        *,
        index: int,
        decision: ContinuityQualityDecision,
        comparison_paths: tuple[str, ...],
    ) -> tuple[str, ContinuityQualityDecision]:
        attempt = 2
        request = AssetRequest(
            request_id=f"character-reference-{profile.character_id}-{index:02d}--repair-01",
            kind="image",
            prompt=(
                f"Regenerate a clean canonical identity reference for {profile.character_id}. "
                f"{_visual_identity_reference_prompt(context.settings.get('visual_identity'))} "
                f"Identity: {profile.description or profile.identity_spec}. "
                f"Repair requirement: {decision.repair_prompt or decision.reason}. "
                "One person only; preserve the identity facts; no crowd, labels, or scene composition."
            ),
            metadata={
                "stage": "character_reference_quality",
                "character_ids": (profile.character_id,),
                "reference_generation": True,
                "repair_attempt": 1,
            },
        )
        suffix = self.provider.output_suffix(request)
        output = context.cache.asset_artifact(
            "characters",
            (
                f"{profile.character_id}/attempts/"
                f"reference-{index:02d}-repair-01{suffix}"
            ),
        )
        asset = self.provider.generate(request, output)
        path = Path(asset.path)
        if not path.is_absolute():
            path = context.project.root / path
        repaired = self.reviewer.review_reference(
            profile,
            path.as_posix(),
            comparison_paths=comparison_paths,
            attempt=attempt,
        )
        return path.as_posix(), repaired


def _active_character_ids(state: PipelineState) -> set[str]:
    if state.character_plan is not None:
        return {
            item.character_id
            for item in state.character_plan.appearances
            if item.continuity_mode != "off"
        }
    if state.assets is None:
        return set()
    return {
        str(character_id)
        for request in state.assets.requests
        for character_id in request.metadata.get("character_ids", ())
    }
