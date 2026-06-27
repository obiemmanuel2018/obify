"""Generate bounded replacement attempts for visual-quality retry decisions."""

from __future__ import annotations

from dataclasses import dataclass, replace
import re

from obify.domain import AssetDecision, AssetDecisionPlan, AssetPlan, AssetRequest, VisualQualityDecision, VisualQualityPlan
from obify.pipeline.context import PipelineContext
from obify.pipeline.persistence import PipelineStatePersistence
from obify.pipeline.stages.asset_stage import AssetProvider, AssetStage
from obify.pipeline.state import PipelineState
from obify.quality.visual_review import MetadataVisualQualityReviewer, VisualQualityReviewer


class VisualRepairError(ValueError):
    """Raised when enforced quality remains unresolved after the repair budget."""


@dataclass(frozen=True)
class VisualRepairStage:
    provider: AssetProvider
    reviewer: VisualQualityReviewer = MetadataVisualQualityReviewer()
    enabled: bool = True
    max_attempts: int = 1
    enforce: bool = False
    name: str = "visual_repair"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.visual_quality is None or state.assets is None:
            return state
        if not self.enabled:
            return state.with_visual_quality(_with_repair_metadata(state.visual_quality, {}, 0, enabled=False))
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        retry_decisions = tuple(item for item in state.visual_quality.decisions if item.status == "retry")
        if not retry_decisions:
            return state.with_visual_quality(_with_repair_metadata(state.visual_quality, {}, 0, enabled=True))

        requests = {item.request_id: item for item in state.assets.requests}
        working = state
        new_decisions: list[VisualQualityDecision] = []
        selections: dict[str, str] = {}
        attempts = 0
        for original in retry_decisions:
            request = requests.get(original.asset_id)
            if request is None:
                new_decisions.append(
                    VisualQualityDecision(
                        asset_id=original.asset_id,
                        status="blocked",
                        reason="Cannot repair visual because its original request is unavailable.",
                        hard_constraint_misses=original.hard_constraint_misses,
                    )
                )
                continue
            repaired = False
            for attempt in range(1, self.max_attempts + 1):
                attempts += 1
                repair_request = _repair_request(request, original, attempt)
                current_assets = working.assets
                assert current_assets is not None
                working = working.with_assets(
                    AssetPlan(
                        requests=(*current_assets.requests, repair_request),
                        assets=current_assets.assets,
                        metadata=current_assets.metadata,
                    )
                )
                working = AssetStage(provider=self.provider).run(context, working)
                repaired_asset = next(asset for asset in working.assets.assets if asset.asset_id == repair_request.request_id)
                working = _with_repair_asset_decision(
                    working,
                    repair_request=repair_request,
                    repaired_asset=repaired_asset,
                    root_request_id=request.request_id,
                )
                decision = self.reviewer.review(repair_request, repaired_asset)
                new_decisions.append(decision)
                if decision.status == "approved":
                    selections[request.request_id] = repaired_asset.asset_id
                    repaired = True
                    break
            if not repaired:
                new_decisions.append(
                    VisualQualityDecision(
                        asset_id=original.asset_id,
                        status="blocked",
                        reason=f"Visual repair budget exhausted after {self.max_attempts} attempt(s).",
                        hard_constraint_misses=original.hard_constraint_misses,
                        metadata={"root_request_id": request.request_id, "repair_budget_exhausted": True},
                    )
                )
        plan = _with_repair_metadata(
            VisualQualityPlan(
                decisions=(*state.visual_quality.decisions, *new_decisions),
                metadata=state.visual_quality.metadata,
            ),
            selections,
            attempts,
            enabled=True,
        )
        final = working.with_visual_quality(plan)
        if attempts:
            # A selected repair changes media inputs. Downstream plans must be rebuilt.
            final = replace(final, templates=None, render=None, assembly=None, review=None)
        unresolved_items = _unresolved_decisions(plan)
        if self.enforce and unresolved_items:
            unresolved = ", ".join(item.asset_id for item in unresolved_items)
            PipelineStatePersistence().persist(context, final, stage_name=self.name)
            raise VisualRepairError(f"visual quality remains unresolved after repair: {unresolved}")
        return final


def _with_repair_asset_decision(
    state: PipelineState,
    *,
    repair_request: AssetRequest,
    repaired_asset,
    root_request_id: str,
) -> PipelineState:
    if state.asset_decisions is None:
        return state
    existing = {decision.request_id for decision in state.asset_decisions.decisions}
    if repair_request.request_id in existing:
        return state
    decision = AssetDecision(
        decision_id=f"asset-decision-{len(state.asset_decisions.decisions) + 1:03d}",
        request_id=repair_request.request_id,
        kind="repair",
        asset_kind=repair_request.kind,
        scene_id=repair_request.scene_id,
        clip_id=repair_request.metadata.get("clip_id") if isinstance(repair_request.metadata.get("clip_id"), str) else None,
        source_path=repaired_asset.path,
        provider=repaired_asset.metadata.get("provider") if isinstance(repaired_asset.metadata.get("provider"), str) else None,
        estimated_cost=None,
        reason=f"Generated repair asset for {root_request_id} after visual quality review requested a retry.",
        metadata={
            "root_request_id": root_request_id,
            "repair_request_id": repair_request.request_id,
            "repair_attempt": repair_request.metadata.get("repair_attempt"),
            "repair_prompt_version": repair_request.metadata.get("repair_prompt_version"),
            "repair_prompt_source": repair_request.metadata.get("repair_prompt_source"),
            "repaired_asset_path": repaired_asset.path,
        },
    )
    return state.with_asset_decisions(
        AssetDecisionPlan(
            decisions=(*state.asset_decisions.decisions, decision),
            metadata={
                **state.asset_decisions.metadata,
                "repair_decision_count": _repair_decision_count((*state.asset_decisions.decisions, decision)),
            },
        )
    )


def _repair_decision_count(decisions: tuple[AssetDecision, ...]) -> int:
    return sum(1 for decision in decisions if decision.kind == "repair")


def _repair_request(request: AssetRequest, decision: VisualQualityDecision, attempt: int) -> AssetRequest:
    root_id = str(request.metadata.get("root_request_id") or request.request_id)
    prompt_plan = _compile_repair_prompt(request, decision, attempt)
    return AssetRequest(
        request_id=f"{root_id}--repair-{attempt:02d}",
        kind=request.kind,
        scene_id=request.scene_id,
        prompt=prompt_plan.prompt,
        duration_sec=request.duration_sec,
        beat_id=request.beat_id,
        script_segment_id=request.script_segment_id,
        style_tags=request.style_tags,
        required=request.required,
        metadata={
            **_repair_metadata(request.metadata),
            "root_request_id": root_id,
            "repair_attempt": attempt,
            "repair_reason": decision.reason,
            "hard_constraint_misses": decision.hard_constraint_misses,
            "repair_prompt": prompt_plan.prompt,
            "repair_prompt_version": prompt_plan.version,
            "repair_prompt_source": prompt_plan.source,
            "repair_positive_constraints": prompt_plan.positive_constraints,
            "repair_negative_constraints": prompt_plan.negative_constraints,
            "repair_prompt_inputs": {
                "original_prompt": request.prompt,
                "reviewer_repair_prompt": decision.repair_prompt,
                "reviewer_reason": decision.reason,
            },
        },
    )


def _with_repair_metadata(
    plan: VisualQualityPlan, selections: dict[str, str], attempts: int, *, enabled: bool
) -> VisualQualityPlan:
    return VisualQualityPlan(
        decisions=plan.decisions,
        metadata={
            **plan.metadata,
            "repair_enabled": enabled,
            "repair_attempt_count": attempts,
            "selected_asset_ids": selections,
        },
    )


def _unresolved_decisions(plan: VisualQualityPlan) -> tuple[VisualQualityDecision, ...]:
    selected = plan.metadata.get("selected_asset_ids", {})
    selected_roots = set(selected) if isinstance(selected, dict) else set()
    unresolved: list[VisualQualityDecision] = []
    for decision in plan.decisions:
        root_id = str(decision.metadata.get("root_request_id") or decision.asset_id.split("--repair-", 1)[0])
        if root_id in selected_roots:
            continue
        if decision.status != "approved":
            unresolved.append(decision)
    return tuple(unresolved)


@dataclass(frozen=True)
class _RepairPromptPlan:
    prompt: str
    positive_constraints: tuple[str, ...]
    negative_constraints: tuple[str, ...]
    source: str
    version: str = "v1"


def _compile_repair_prompt(request: AssetRequest, decision: VisualQualityDecision, attempt: int) -> _RepairPromptPlan:
    positive_constraints, negative_constraints = _constraint_guidance(decision)
    template_hints = _string_tuple(request.metadata.get("template_composition_hints", ()))
    reviewer_prompt = _clean_text(decision.repair_prompt)
    original_prompt = _clean_text(request.prompt)
    reason = _clean_text(decision.reason)
    sections = [
        "Regenerate this visual from scratch. Do not reuse the rejected image.",
        f"Original brief: {original_prompt}" if original_prompt else "",
        f"Quality reviewer rejected it because: {reason}" if reason else "",
        f"Reviewer repair direction: {reviewer_prompt}" if reviewer_prompt else "",
        _constraint_section("Required visual outcome", positive_constraints),
        _constraint_section("Hard negative constraints", negative_constraints),
        _constraint_section("Template composition requirements", template_hints),
        "No readable text. No modern objects unless explicitly required. Professional cinematic documentary style.",
        f"Repair attempt {attempt}: prioritize the hard negative constraints over decorative detail.",
    ]
    return _RepairPromptPlan(
        prompt=" ".join(item for item in sections if item).strip(),
        positive_constraints=positive_constraints,
        negative_constraints=negative_constraints,
        source="compiled_from_quality_decision",
    )


def _constraint_guidance(decision: VisualQualityDecision) -> tuple[tuple[str, ...], tuple[str, ...]]:
    positives: list[str] = []
    negatives: list[str] = []
    for miss in decision.hard_constraint_misses:
        normalized = _normalize_miss(miss)
        if normalized in {"dry_brook", "dry_streambed", "flowing_water"}:
            positives.extend(
                [
                    "Show a completely dry brook or dry streambed with exposed stones, dust, and cracked earth.",
                    "Any water evidence must be absent or limited to tiny still puddles only if unavoidable.",
                ]
            )
            negatives.extend(
                [
                    "NO flowing water.",
                    "Do not include a river, stream, current, waterfall, wet channel, reflective water path, or moving water.",
                    "Do not make the brook look wet, active, blue, or freshly flowing.",
                ]
            )
        elif normalized in {"no_readable_text", "readable_text", "text"}:
            negatives.append("NO readable text, captions, signs, labels, logos, or typography inside the generated image.")
        elif normalized in {"modern_objects", "anachronism", "historical_accuracy"}:
            negatives.append("Do not include modern objects, modern clothing, modern buildings, vehicles, wires, or electronics.")
        elif normalized in {"subject_right_third", "lower_left_empty", "safe_area"}:
            positives.append("Keep the main subject on the right third and preserve clean empty lower-left space for graphics.")
        else:
            positives.append(f"Correct this hard miss: {miss}.")
            negatives.append(f"Do not repeat this rejected issue: {miss}.")
    return _dedupe(positives), _dedupe(negatives)


def _repair_metadata(metadata: dict[str, object]) -> dict[str, object]:
    import_keys = {"source_path", "local_path", "image_path", "video_path", "imported"}
    return {key: value for key, value in metadata.items() if key not in import_keys}


def _constraint_section(label: str, items: tuple[str, ...]) -> str:
    if not items:
        return ""
    return f"{label}: " + " ".join(f"{item}" for item in items)


def _normalize_miss(value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
    if "flowing" in normalized and "water" in normalized:
        return "flowing_water"
    if "dry" in normalized and ("brook" in normalized or "stream" in normalized):
        return "dry_brook"
    if "readable" in normalized and "text" in normalized:
        return "readable_text"
    if "modern" in normalized:
        return "modern_objects"
    return normalized


def _clean_text(value: object) -> str:
    return " ".join(str(value or "").split())


def _string_tuple(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(_clean_text(item) for item in value if _clean_text(item))


def _dedupe(items: list[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return tuple(result)
