"""Choose a scene template early enough to direct visual composition."""

from __future__ import annotations

from dataclasses import dataclass

from obify.domain import TemplateDirection, TemplateDirectionPlan
from obify.pipeline.context import PipelineContext
from obify.pipeline.stage_cache import (
    STAGE_INPUT_ATTRS,
    stage_cache_enabled,
    state_attrs_stage_cache_fingerprint,
    value_matches_stage_cache,
)
from obify.pipeline.state import PipelineState
from obify.templates.abstraction import StaticTemplateAdapter, TemplateRegistry, TemplateRouter, TemplateSpec
from obify.templates.library_v2 import discover_template_library_paths, load_template_registry


@dataclass(frozen=True)
class TemplateDirectionStage:
    registry: TemplateRegistry | None = None
    renderer_preference: tuple[str, ...] = ("static", "ffmpeg", "after_effects", "remotion")
    name: str = "template_direction"

    def cache_fingerprint(self, context: PipelineContext, state: PipelineState) -> str | None:
        registry = self.registry or _registry_from_context(context) or _fallback_registry()
        return state_attrs_stage_cache_fingerprint(
            context,
            state,
            stage_name=self.name,
            input_attrs=STAGE_INPUT_ATTRS[self.name],
            extra={
                "renderer_preference": self.renderer_preference,
                "registry": _registry_signature(registry),
            },
        )

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        input_fingerprint = self.cache_fingerprint(context, state)
        if state.template_direction is not None and (
            not stage_cache_enabled(context.settings)
            or value_matches_stage_cache(state.template_direction, input_fingerprint=input_fingerprint)
        ):
            return state
        registry = self.registry or _registry_from_context(context) or _fallback_registry()
        router = TemplateRouter(registry=registry, renderer_preference=self.renderer_preference)
        directions = []
        for scene in state.scenes:
            route = router.route_scene(scene)
            spec = route.template
            directions.append(
                TemplateDirection(
                    scene_id=scene.scene_id,
                    template_id=spec.template_id,
                    renderer=spec.renderer,
                    role=spec.role,
                    visual_slot_ids=tuple(slot.slot_id for slot in spec.slots if slot.kind in {"image", "video"}),
                    required_slot_ids=tuple(slot.slot_id for slot in spec.slots if slot.required),
                    composition_hints=_composition_hints(spec.metadata),
                    repeatable=bool(spec.metadata.get("repeatable", True)),
                )
            )
        return state.with_template_direction(
            TemplateDirectionPlan(
                directions=tuple(directions),
                metadata={"stage": self.name, "template_count": len(registry.templates)},
            )
        )


def _registry_from_context(context: PipelineContext) -> TemplateRegistry | None:
    raw_paths = context.settings.get("template_library_paths")
    paths = tuple(raw_paths) if isinstance(raw_paths, (list, tuple)) else ()
    registry = load_template_registry((*paths, *discover_template_library_paths(context.project.root)))
    return registry if registry.templates else None


def _fallback_registry() -> TemplateRegistry:
    return TemplateRegistry().add(StaticTemplateAdapter().inspect("documentary-photo-card"))


def _registry_signature(registry: TemplateRegistry) -> tuple[dict, ...]:
    return tuple(_template_signature(template) for template in sorted(registry.templates, key=lambda item: item.template_id))


def _template_signature(template: TemplateSpec) -> dict:
    return {
        "template_id": template.template_id,
        "renderer": template.renderer,
        "role": template.role,
        "tags": template.tags,
        "duration_sec": template.duration_sec,
        "supports_scene": template.supports_scene,
        "supports_episode": template.supports_episode,
        "slot_ids": tuple(slot.slot_id for slot in template.slots),
        "required_slot_ids": tuple(slot.slot_id for slot in template.slots if slot.required),
        "composition_hints": _composition_hints(template.metadata),
    }


def _composition_hints(metadata: dict) -> tuple[str, ...]:
    values = metadata.get("composition_hints", metadata.get("safe_area_hints", ()))
    if isinstance(values, str):
        return (values,)
    if isinstance(values, (list, tuple)):
        return tuple(str(value).strip() for value in values if str(value).strip())
    return ()
