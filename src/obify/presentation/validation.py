from __future__ import annotations

from typing import Any

from obify.presentation.catalog import PatternProp, PresentationCatalog, ScenePattern
from obify.presentation.models import PresentationError, PresentationIntent


def validate_intent_against_catalog(
    intent: PresentationIntent,
    catalog: PresentationCatalog,
) -> None:
    """Validate semantic presentation intent against one loaded catalog."""

    family = catalog.template_family(intent.treatment.template_family)
    if family is None:
        raise PresentationError(
            f"unknown template family: {intent.treatment.template_family!r}"
        )
    style_pack = catalog.style_pack(intent.treatment.style_pack)
    if style_pack is None:
        raise PresentationError(f"unknown style pack: {intent.treatment.style_pack!r}")
    if (
        style_pack.template_families
        and intent.treatment.template_family not in style_pack.template_families
    ):
        raise PresentationError(
            f"style pack {style_pack.id!r} does not support template family {family.id!r}"
        )
    for scene in intent.scenes:
        if scene.pattern not in family.patterns:
            raise PresentationError(
                f"scene {scene.scene_id!r} uses pattern {scene.pattern!r} "
                f"outside template family {family.id!r}"
            )
        pattern = catalog.pattern(scene.pattern)
        if pattern is None:
            raise PresentationError(f"unknown scene pattern: {scene.pattern!r}")
        validate_pattern_props(scene.scene_id, scene.props, pattern)
    scene_ids = {scene.scene_id for scene in intent.scenes}
    for event in intent.event_intents():
        if event.scene_id not in scene_ids:
            raise PresentationError(
                f"presentation event {event.id!r} references unknown scene: {event.scene_id!r}"
            )
        if event.component not in family.patterns:
            raise PresentationError(
                f"presentation event {event.id!r} uses component {event.component!r} "
                f"outside template family {family.id!r}"
            )
        pattern = catalog.pattern(event.component)
        if pattern is None:
            raise PresentationError(f"unknown presentation event component: {event.component!r}")
        validate_pattern_props(event.id, event.props, pattern)


def validate_pattern_props(
    scene_id: str,
    props: dict[str, Any],
    pattern: ScenePattern,
) -> None:
    schema = pattern.props
    if not schema.additional_properties:
        unknown = sorted(set(props) - set(schema.fields))
        if unknown:
            raise PresentationError(
                f"scene {scene_id!r} pattern {pattern.id!r} contains unsupported "
                f"props: {', '.join(unknown)}"
            )
    missing = [
        name
        for name, prop in schema.fields.items()
        if prop.required and not _has_value(props.get(name))
    ]
    if missing:
        raise PresentationError(
            f"scene {scene_id!r} pattern {pattern.id!r} is missing required "
            f"props: {', '.join(missing)}"
        )
    for name, value in props.items():
        prop = schema.fields.get(name)
        if prop is not None:
            _validate_prop_value(scene_id, name, value, prop)


def _validate_prop_value(
    scene_id: str,
    name: str,
    value: Any,
    prop: PatternProp,
) -> None:
    if prop.type == "string":
        valid = isinstance(value, str) and bool(value.strip())
        expected = "a non-empty string"
    elif prop.type == "number_or_string":
        valid = (
            isinstance(value, (int, float, str))
            and not isinstance(value, bool)
            and (not isinstance(value, str) or bool(value.strip()))
        )
        expected = "a number or non-empty string"
    else:
        valid = (
            isinstance(value, list)
            and bool(value)
            and all(isinstance(item, str) and bool(item.strip()) for item in value)
        )
        expected = "a non-empty list of strings"
    if not valid:
        raise PresentationError(f"scene {scene_id!r} prop {name!r} must be {expected}")


def _has_value(value: Any) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, list):
        return bool(value)
    return value is not None and not isinstance(value, bool)
