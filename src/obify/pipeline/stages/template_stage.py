from __future__ import annotations

from dataclasses import dataclass

from obify.domain import (
    AssetRef,
    CopyItem,
    ScenePlan,
    TemplateAssignment,
    TemplateDirection,
    TemplatePlan,
    TemplateRecommendation,
    TemplateSlot,
    TemplateSlotFill,
    TemplateUsage,
    TemplateUsagePlan,
)
from obify.agents import (
    AgentContractError,
    AgentInput,
    AgentRegistry,
    agent_failure_diagnostic,
    agent_trace_metadata,
    validated_intent,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.templates.abstraction import StaticTemplateAdapter, TemplateRegistry, TemplateRoute, TemplateRouter
from obify.templates.library_v2 import discover_template_library_paths, load_template_registry


@dataclass(frozen=True)
class TemplateStage:
    """Assign optional templates to scenes and fill their slots."""

    registry: TemplateRegistry | None = None
    agents: AgentRegistry | None = None
    renderer_preference: tuple[str, ...] = ("static", "ffmpeg", "after_effects", "remotion")
    fallback_template_id: str = "documentary-photo-card"
    name: str = "template"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.templates is not None and state.templates.assignments:
            return state

        registry = self.registry or _registry_from_context(context) or _fallback_registry(self.fallback_template_id)
        router = TemplateRouter(registry=registry, renderer_preference=self.renderer_preference)
        assignments = tuple(
            self._assignment_for_scene(
                scene=scene,
                router=router,
                registry=registry,
                assets=_assets_for_template_selection(state),
                copy_items=_copy_items_for_scene(state, scene.scene_id),
                voiceover_path=state.timing.voiceover.path if state.timing and state.timing.voiceover else None,
                direction=_template_direction_for_scene(state, scene.scene_id),
            )
            for scene in state.scenes
        )
        usage_plan = _template_usage_plan(assignments=assignments, state=state, registry=registry)
        plan = TemplatePlan(
            assignments=assignments,
            fallback_renderer="ffmpeg",
            metadata={
                "stage": self.name,
                "template_count": len(registry.templates),
                "assignment_count": len(assignments),
                "template_usage_count": len(usage_plan.usages),
                "template_roles": _template_role_grammar(registry),
                "creative_director_used_count": _creative_director_used_count(assignments),
                "creative_director_recommended_count": _creative_director_recommended_count(assignments),
                "creative_director_avoided_template_count": _creative_director_avoided_template_count(assignments),
                "routing": "scored",
                "optional": True,
            },
        )
        return state.with_templates(plan).with_template_usage(usage_plan)

    def _assignment_for_scene(
        self,
        *,
        scene: ScenePlan,
        router: TemplateRouter,
        registry: TemplateRegistry,
        assets: tuple[AssetRef, ...],
        copy_items: tuple[CopyItem, ...],
        voiceover_path: str | None,
        direction: TemplateDirection | None,
    ) -> TemplateAssignment:
        recommendation, diagnostic = self._recommendation_for_scene(scene=scene, registry=registry)
        if direction is not None:
            recommendation = TemplateRecommendation(
                scene_id=scene.scene_id,
                preferred_template_id=direction.template_id,
                reason="Template direction selected before visual generation.",
            metadata={"template_direction": True, "composition_hints": direction.composition_hints},
            )
        return _assignment_for_scene(
            scene=scene,
            recommendation=recommendation,
            route=router.route_scene(scene, recommendation=recommendation),
            renderer_preference=router.renderer_preference,
            assets=assets,
            copy_items=copy_items,
            voiceover_path=voiceover_path,
            agent_diagnostic=diagnostic,
        )

    def _recommendation_for_scene(
        self,
        *,
        scene: ScenePlan,
        registry: TemplateRegistry,
    ) -> tuple[TemplateRecommendation | None, dict | None]:
        if self.agents is None or self.agents.get("creative_director") is None:
            return None, None
        result = self.agents.run(
            AgentInput(
                role="creative_director",
                task="Recommend a template strategy for one scene.",
                context={
                    "scene_id": scene.scene_id,
                    "scene_title": scene.title,
                    "scene_role": scene.role,
                    "narration": scene.narration,
                    "desired_template_tags": scene.desired_template_tags,
                    "available_templates": tuple(
                        {
                            "template_id": template.template_id,
                            "renderer": template.renderer,
                            "tags": template.tags,
                            "slot_count": len(template.slots),
                        }
                        for template in registry.templates
                    ),
                },
                constraints=(
                    "recommend only templates from available_templates",
                    "prefer scene-appropriate visual grammar",
                    "do not render or mutate project files",
                ),
            )
        )
        try:
            intent = validated_intent(result, role="creative_director")
        except AgentContractError as exc:
            return None, agent_failure_diagnostic(
                result,
                role="creative_director",
                source="creative_director_agent",
                error=exc,
                stage=self.name,
                fallback="scored template routing",
            )
        return (
            TemplateRecommendation(
                scene_id=scene.scene_id,
                preferred_template_id=_string_or_none(intent.get("template_id") or intent.get("preferred_template_id")),
                preferred_tags=_string_tuple(intent.get("tags") or intent.get("preferred_tags")),
                avoid_template_ids=_string_tuple(intent.get("avoid_template_ids")),
                reason=_string_or_none(intent.get("reason")),
                confidence=result.confidence,
                metadata={
                    "agent": "creative_director",
                    **agent_trace_metadata(result, role="creative_director", source="creative_director_agent"),
                    "messages": tuple(
                        {"level": message.level, "code": message.code, "message": message.message}
                        for message in result.messages
                    ),
                },
            ),
            None,
        )


def _fallback_registry(template_id: str) -> TemplateRegistry:
    adapter = StaticTemplateAdapter()
    return TemplateRegistry().add(adapter.inspect(template_id))


def _registry_from_context(context: PipelineContext) -> TemplateRegistry | None:
    raw_paths = context.settings.get("template_library_paths")
    paths = tuple(raw_paths) if isinstance(raw_paths, list | tuple) else ()
    discovered = discover_template_library_paths(context.project.root)
    registry = load_template_registry((*paths, *discovered))
    if not registry.templates:
        return None
    return registry


def _assignment_for_scene(
    *,
    scene: ScenePlan,
    recommendation: TemplateRecommendation | None,
    route: TemplateRoute,
    renderer_preference: tuple[str, ...],
    assets: tuple[AssetRef, ...],
    copy_items: tuple[CopyItem, ...],
    voiceover_path: str | None,
    agent_diagnostic: dict | None = None,
) -> TemplateAssignment:
    spec = route.template
    fills = tuple(
        fill
        for slot in spec.slots
        if (
            fill := _fill_slot(
                slot=slot,
                scene=scene,
                assets=assets,
                copy_items=copy_items,
                voiceover_path=voiceover_path,
            )
        )
        is not None
    )
    filled_slot_ids = tuple(fill.slot_id for fill in fills)
    required_slot_ids = tuple(slot.slot_id for slot in spec.slots if slot.required)
    optional_slot_ids = tuple(slot.slot_id for slot in spec.slots if not slot.required)
    slot_kinds = {slot.slot_id: slot.kind for slot in spec.slots}
    return TemplateAssignment(
        assignment_id=f"template-{scene.scene_id}",
        scene_id=scene.scene_id,
        template_id=spec.template_id,
        renderer=spec.renderer,
        scope="scene",
        slot_fills=fills,
        reason=route.reason,
        metadata={
            "stage": "template",
            "template_name": spec.name,
            "template_role": spec.role,
            "template_duration_sec": spec.duration_sec,
            "template_repeatable": bool(spec.metadata.get("repeatable", True)),
            "entry_comp": _string_or_none(spec.metadata.get("entry_comp")),
            "render_comp": _string_or_none(spec.metadata.get("render_comp")) or _string_or_none(spec.metadata.get("entry_comp")),
            "slot_timings": _slot_timings(spec),
            "template_composition_hints": _composition_hints(spec.metadata),
            "scene_role": scene.role,
            "route_score": route.score,
            "selection_kind": route.selection_kind,
            "renderer_preference": renderer_preference,
            "candidate_count": len(route.candidates),
            "candidate_template_ids": tuple(candidate.template_id for candidate in route.candidates),
            "routing_explanation": _routing_explanation(
                route=route,
                recommendation=recommendation,
                renderer_preference=renderer_preference,
            ),
            "creative_director": _recommendation_metadata(recommendation),
            **({"agent_diagnostics": (agent_diagnostic,)} if agent_diagnostic else {}),
            "required_slot_ids": required_slot_ids,
            "optional_slot_ids": optional_slot_ids,
            "slot_kinds": slot_kinds,
            "filled_slot_ids": filled_slot_ids,
            "copy_used_slot_ids": tuple(
                fill.slot_id for fill in fills if fill.kind == "text" and _copy_for_slot(copy_items, fill.slot_id) is not None
            ),
            "missing_required_slot_ids": tuple(slot_id for slot_id in required_slot_ids if slot_id not in filled_slot_ids),
            "missing_optional_slot_ids": tuple(slot_id for slot_id in optional_slot_ids if slot_id not in filled_slot_ids),
            "optional": True,
        },
    )


def _template_usage_plan(
    *,
    assignments: tuple[TemplateAssignment, ...],
    state: PipelineState,
    registry: TemplateRegistry,
) -> TemplateUsagePlan:
    scene_usages = tuple(_usage_from_assignment(assignment) for assignment in assignments)
    clip_usages = _clip_usages(state=state, assignments=assignments, registry=registry)
    return TemplateUsagePlan(
        usages=(*scene_usages, *clip_usages),
        metadata={
            "stage": "template",
            "scene_usage_count": len(scene_usages),
            "clip_usage_count": len(clip_usages),
            "template_roles": _template_role_grammar(registry),
            "renderer_neutral": True,
        },
    )


def _usage_from_assignment(assignment: TemplateAssignment) -> TemplateUsage:
    return TemplateUsage(
        usage_id=f"usage-{assignment.assignment_id}",
        template_id=assignment.template_id,
        renderer=assignment.renderer,
        scene_id=assignment.scene_id,
        role=_string_or_none(assignment.metadata.get("template_role")),
        slot_ids=tuple(fill.slot_id for fill in assignment.slot_fills),
        reason=assignment.reason,
        metadata={
            "scope": assignment.scope,
            "assignment_id": assignment.assignment_id,
            "required_slot_ids": assignment.metadata.get("required_slot_ids", ()),
            "filled_slot_ids": assignment.metadata.get("filled_slot_ids", ()),
            "missing_required_slot_ids": assignment.metadata.get("missing_required_slot_ids", ()),
        },
    )


def _clip_usages(
    *,
    state: PipelineState,
    assignments: tuple[TemplateAssignment, ...],
    registry: TemplateRegistry,
) -> tuple[TemplateUsage, ...]:
    if state.clips is None or not state.clips.clips:
        return ()
    assignment_by_scene = {assignment.scene_id: assignment for assignment in assignments}
    usages: list[TemplateUsage] = []
    for clip in state.clips.clips:
        if not clip.template_role:
            continue
        assignment = assignment_by_scene.get(clip.scene_id)
        if assignment is None:
            continue
        spec = registry.get(assignment.template_id)
        slot_ids = tuple(slot.slot_id for slot in spec.slots) if spec else tuple(fill.slot_id for fill in assignment.slot_fills)
        usages.append(
            TemplateUsage(
                usage_id=f"usage-{clip.clip_id}",
                template_id=assignment.template_id,
                renderer=assignment.renderer,
                scene_id=clip.scene_id,
                clip_id=clip.clip_id,
                role=clip.template_role,
                slot_ids=slot_ids,
                reason=f"Clip role {clip.template_role} uses scene template {assignment.template_id}.",
                metadata={
                    "scope": "clip",
                    "assignment_id": assignment.assignment_id,
                    "clip_start_sec": clip.start_sec,
                    "clip_end_sec": clip.end_sec,
                    "clip_duration_sec": clip.duration_sec,
                    "motion_style": clip.motion_style,
                    "template_repeatable": assignment.metadata.get("template_repeatable", True),
                },
            )
        )
    return tuple(usages)


def _template_role_grammar(registry: TemplateRegistry) -> tuple[dict[str, object], ...]:
    return tuple(
        {
            "template_id": template.template_id,
            "role": template.role,
            "renderer": template.renderer,
            "slot_ids": tuple(slot.slot_id for slot in template.slots),
            "required_slot_ids": tuple(slot.slot_id for slot in template.slots if slot.required),
            "duration_sec": template.duration_sec,
            "repeatable": bool(template.metadata.get("repeatable", True)),
            "composition_hints": _composition_hints(template.metadata),
        }
        for template in registry.templates
    )


def _slot_timings(spec) -> dict[str, dict[str, float]]:
    timings: dict[str, dict[str, float]] = {}
    raw = spec.metadata.get("slot_timings")
    if isinstance(raw, dict):
        for slot_id, value in raw.items():
            if not isinstance(slot_id, str) or not isinstance(value, dict):
                continue
            start_sec = _float_or_none(value.get("start_sec"))
            end_sec = _float_or_none(value.get("end_sec"))
            if start_sec is None and end_sec is None:
                continue
            timings[slot_id] = {
                **({"start_sec": start_sec} if start_sec is not None else {}),
                **({"end_sec": end_sec} if end_sec is not None else {}),
            }
    for slot in spec.slots:
        start_sec = _float_or_none(slot.metadata.get("start_sec"))
        end_sec = _float_or_none(slot.metadata.get("end_sec"))
        if start_sec is None and end_sec is None:
            continue
        timings[slot.slot_id] = {
            **({"start_sec": start_sec} if start_sec is not None else {}),
            **({"end_sec": end_sec} if end_sec is not None else {}),
        }
    return timings


def _routing_explanation(
    *,
    route: TemplateRoute,
    recommendation: TemplateRecommendation | None,
    renderer_preference: tuple[str, ...],
) -> dict:
    return {
        "selected_template_id": route.template.template_id,
        "selected_renderer": route.template.renderer,
        "selected_score": route.score,
        "selected_reason": route.reason,
        "selection_kind": route.selection_kind,
        "renderer_preference": renderer_preference,
        "creative_director_override": route.selection_kind == "creative_director_preferred",
        "creative_director_preferred_template_id": recommendation.preferred_template_id if recommendation else None,
        "candidate_count": len(route.candidates),
        "candidates": tuple(_candidate_explanation(candidate, index) for index, candidate in enumerate(route.candidates, 1)),
    }


def _candidate_explanation(candidate, rank: int) -> dict:
    return {
        "rank": rank,
        "template_id": candidate.template_id,
        "renderer": candidate.renderer,
        "score": candidate.score,
        "reasons": candidate.reasons,
    }


def _fill_slot(
    *,
    slot: TemplateSlot,
    scene: ScenePlan,
    assets: tuple[AssetRef, ...],
    copy_items: tuple[CopyItem, ...],
    voiceover_path: str | None,
) -> TemplateSlotFill | None:
    if slot.kind == "text":
        copy_item = _copy_for_slot(copy_items, slot.slot_id)
        if copy_item is not None:
            return TemplateSlotFill(
                slot_id=slot.slot_id,
                kind=slot.kind,
                value=copy_item.text,
                confidence=copy_item.confidence,
            )
        return TemplateSlotFill(slot_id=slot.slot_id, kind=slot.kind, value=scene.title, confidence=0.8)
    if slot.kind in {"image", "video"}:
        asset = _first_scene_asset(scene.scene_id, assets, slot.kind)
        if asset is None and slot.kind == "image":
            asset = _first_scene_asset(scene.scene_id, assets, "video")
        if asset is None:
            return None
        return TemplateSlotFill(
            slot_id=slot.slot_id,
            kind=slot.kind,
            value=asset.path,
            asset_id=asset.asset_id,
            confidence=0.75,
        )
    if slot.kind == "audio" and voiceover_path:
        return TemplateSlotFill(slot_id=slot.slot_id, kind=slot.kind, value=voiceover_path, asset_id="voiceover-main")
    return None


def _composition_hints(metadata: dict) -> tuple[str, ...]:
    values = metadata.get("composition_hints", metadata.get("safe_area_hints", ()))
    if isinstance(values, str):
        return (values,)
    if isinstance(values, (list, tuple)):
        return tuple(str(value).strip() for value in values if str(value).strip())
    return ()


def _first_scene_asset(scene_id: str, assets: tuple[AssetRef, ...], kind: str) -> AssetRef | None:
    for asset in assets:
        if asset.scene_id == scene_id and asset.kind == kind:
            return asset
    return None


def _assets_for_template_selection(state: PipelineState) -> tuple[AssetRef, ...]:
    if state.assets is None:
        return ()
    selected = state.visual_quality.metadata.get("selected_asset_ids", {}) if state.visual_quality else {}
    selected_ids = set(selected.values()) if isinstance(selected, dict) else set()
    assets = state.assets.assets
    return tuple(asset for asset in assets if asset.asset_id in selected_ids) + tuple(
        asset for asset in assets if asset.asset_id not in selected_ids
    )


def _copy_items_for_scene(state: PipelineState, scene_id: str) -> tuple[CopyItem, ...]:
    if state.copy is None:
        return ()
    return tuple(item for item in state.copy.items if item.scene_id == scene_id)


def _copy_for_slot(copy_items: tuple[CopyItem, ...], slot_id: str) -> CopyItem | None:
    return next((item for item in copy_items if item.slot_id == slot_id), None)


def _template_direction_for_scene(state: PipelineState, scene_id: str) -> TemplateDirection | None:
    if state.template_direction is None:
        return None
    return next((item for item in state.template_direction.directions if item.scene_id == scene_id), None)


def _creative_director_used_count(assignments: tuple[TemplateAssignment, ...]) -> int:
    return sum(1 for assignment in assignments if _creative_director_metadata(assignment).get("used") is True)


def _creative_director_recommended_count(assignments: tuple[TemplateAssignment, ...]) -> int:
    return sum(
        1
        for assignment in assignments
        if _creative_director_metadata(assignment).get("preferred_template_id")
        or _creative_director_metadata(assignment).get("preferred_tags")
    )


def _creative_director_avoided_template_count(assignments: tuple[TemplateAssignment, ...]) -> int:
    count = 0
    for assignment in assignments:
        avoid_template_ids = _creative_director_metadata(assignment).get("avoid_template_ids")
        if isinstance(avoid_template_ids, (tuple, list)):
            count += len(avoid_template_ids)
    return count


def _creative_director_metadata(assignment: TemplateAssignment) -> dict:
    value = assignment.metadata.get("creative_director")
    return value if isinstance(value, dict) else {}


def _recommendation_metadata(recommendation: TemplateRecommendation | None) -> dict:
    if recommendation is None:
        return {"used": False}
    return {
        "used": True,
        "preferred_template_id": recommendation.preferred_template_id,
        "preferred_tags": recommendation.preferred_tags,
        "avoid_template_ids": recommendation.avoid_template_ids,
        "reason": recommendation.reason,
        "confidence": recommendation.confidence,
        **recommendation.metadata,
    }


def _string_or_none(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _float_or_none(value) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _string_tuple(value) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()
