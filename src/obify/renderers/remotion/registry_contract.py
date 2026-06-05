from __future__ import annotations

import json
from importlib.resources import files
from pathlib import Path
from typing import Any

from obify.presentation.catalog import PresentationCatalog


class RemotionRegistryContractError(ValueError):
    pass


def load_remotion_registry_contract(path: Path | None = None) -> dict[str, Any]:
    """Load the compact Remotion registry contract used by Python exporters."""

    if path is not None:
        try:
            return _contract_from_json(path.read_text(encoding="utf-8"), source=str(path))
        except OSError as exc:
            raise RemotionRegistryContractError(
                f"could not read Remotion registry contract: {path}"
            ) from exc

    resource = files("obify.renderers.remotion").joinpath("visual_registry_contract.json")
    return _contract_from_json(
        resource.read_text(encoding="utf-8"),
        source="built-in Remotion registry contract",
    )


def validate_catalog_alignment(
    catalog: PresentationCatalog,
    family_id: str,
    *,
    contract: dict[str, Any] | None = None,
) -> list[str]:
    """Return Remotion registry compatibility errors for a catalog family."""

    contract = contract or load_remotion_registry_contract()
    family = catalog.template_family(family_id)
    if family is None:
        return [f"catalog does not define template family {family_id!r}"]

    contract_family = _contract_family(contract, family_id)
    if contract_family is None:
        return [f"Remotion registry does not define template family {family_id!r}"]

    contract_patterns = set(_contract_patterns(contract_family))
    errors: list[str] = []
    for pattern_id in family.patterns:
        if pattern_id not in contract_patterns:
            errors.append(
                f"catalog family {family_id!r} allows pattern {pattern_id!r}, "
                "but Remotion has no registry contract for it"
            )
    return errors


def assert_catalog_alignment(
    catalog: PresentationCatalog,
    family_id: str,
    *,
    contract: dict[str, Any] | None = None,
) -> None:
    errors = validate_catalog_alignment(catalog, family_id, contract=contract)
    if errors:
        raise RemotionRegistryContractError("; ".join(errors))


def validate_plan_alignment(
    plan: dict[str, Any],
    *,
    contract: dict[str, Any] | None = None,
) -> list[str]:
    """Return Remotion registry compatibility errors for one resolved plan."""

    contract = contract or load_remotion_registry_contract()
    family_id = _text(plan.get("template_family"))
    if not family_id:
        return ["presentation plan template_family must be a non-empty string"]
    contract_family = _contract_family(contract, family_id)
    if contract_family is None:
        return [f"Remotion registry does not define template family {family_id!r}"]
    contract_patterns = set(_contract_patterns(contract_family))

    scenes = plan.get("scenes")
    if not isinstance(scenes, list):
        return ["presentation plan scenes must be a list"]

    errors: list[str] = []
    for index, scene in enumerate(scenes):
        if not isinstance(scene, dict):
            errors.append(f"presentation plan scene {index} must be an object")
            continue
        scene_id = _text(scene.get("scene_id")) or f"#{index}"
        pattern_id = _text(scene.get("pattern"))
        if not pattern_id:
            errors.append(f"presentation plan scene {scene_id!r} pattern must be a non-empty string")
            continue
        if pattern_id not in contract_patterns:
            errors.append(
                f"presentation plan scene {scene_id!r} uses pattern {pattern_id!r}, "
                f"but Remotion family {family_id!r} has no registry contract for it"
            )

    raw_events = plan.get("events", [])
    if raw_events is None:
        raw_events = []
    if not isinstance(raw_events, list):
        errors.append("presentation plan events must be a list")
        return errors
    for index, event in enumerate(raw_events):
        if not isinstance(event, dict):
            errors.append(f"presentation plan event {index} must be an object")
            continue
        event_id = _text(event.get("id")) or f"#{index}"
        component = _text(event.get("component"))
        if not component:
            errors.append(f"presentation plan event {event_id!r} component must be a non-empty string")
            continue
        if component not in contract_patterns:
            errors.append(
                f"presentation plan event {event_id!r} uses component {component!r}, "
                f"but Remotion family {family_id!r} has no registry contract for it"
            )
    return errors


def assert_plan_alignment(
    plan: dict[str, Any],
    *,
    contract: dict[str, Any] | None = None,
) -> None:
    errors = validate_plan_alignment(plan, contract=contract)
    if errors:
        raise RemotionRegistryContractError("; ".join(errors))


def validate_operating_contract_alignment(
    operating_contract: dict[str, Any],
    *,
    render_family: str | None = None,
    contract: dict[str, Any] | None = None,
) -> list[str]:
    """Return Remotion registry compatibility errors for renderer layout contracts."""

    contract = contract or load_remotion_registry_contract()
    family_id = render_family or _text(operating_contract.get("content_mode"))
    if not family_id:
        return ["presentation operating contract content_mode must be a non-empty string"]
    contract_family = _contract_family(contract, family_id)
    if contract_family is None:
        return [f"Remotion registry does not define template family {family_id!r}"]
    contract_patterns = set(_contract_patterns(contract_family))
    errors: list[str] = []

    draft = operating_contract.get("draft")
    if isinstance(draft, dict):
        raw_draft_scenes = draft.get("scenes", [])
        if isinstance(raw_draft_scenes, list):
            for scene_index, scene in enumerate(raw_draft_scenes):
                if not isinstance(scene, dict):
                    errors.append(f"presentation draft scene {scene_index} must be an object")
                    continue
                scene_id = _text(scene.get("scene_id")) or f"#{scene_index}"
                decisions = scene.get("decisions", [])
                if not isinstance(decisions, list):
                    errors.append(f"presentation draft scene {scene_id!r} decisions must be a list")
                    continue
                for decision_index, decision in enumerate(decisions):
                    if not isinstance(decision, dict):
                        errors.append(
                            f"presentation draft scene {scene_id!r} decision {decision_index} must be an object"
                        )
                        continue
                    component = _text(decision.get("component"))
                    if component and component not in contract_patterns:
                        errors.append(
                            f"presentation draft scene {scene_id!r} decision {decision_index} "
                            f"uses component {component!r}, but Remotion family {family_id!r} "
                            "has no registry contract for it"
                        )

    layout = operating_contract.get("layout")
    if not isinstance(layout, dict):
        errors.append("presentation operating contract layout must be an object")
        return errors
    raw_layout_scenes = layout.get("scenes")
    if not isinstance(raw_layout_scenes, list):
        errors.append("presentation operating contract layout.scenes must be a list")
        return errors
    for scene_index, scene in enumerate(raw_layout_scenes):
        if not isinstance(scene, dict):
            errors.append(f"presentation layout scene {scene_index} must be an object")
            continue
        scene_id = _text(scene.get("scene_id")) or f"#{scene_index}"
        elements = scene.get("elements", [])
        if not isinstance(elements, list):
            errors.append(f"presentation layout scene {scene_id!r} elements must be a list")
            continue
        for element_index, element in enumerate(elements):
            if not isinstance(element, dict):
                errors.append(
                    f"presentation layout scene {scene_id!r} element {element_index} must be an object"
                )
                continue
            component = _text(element.get("component"))
            if not component:
                errors.append(
                    f"presentation layout scene {scene_id!r} element {element_index} "
                    "component must be a non-empty string"
                )
                continue
            if component not in contract_patterns:
                errors.append(
                    f"presentation layout scene {scene_id!r} element {element_index} "
                    f"uses component {component!r}, but Remotion family {family_id!r} "
                    "has no registry contract for it"
                )
    return errors


def assert_operating_contract_alignment(
    operating_contract: dict[str, Any],
    *,
    render_family: str | None = None,
    contract: dict[str, Any] | None = None,
) -> None:
    errors = validate_operating_contract_alignment(
        operating_contract,
        render_family=render_family,
        contract=contract,
    )
    if errors:
        raise RemotionRegistryContractError("; ".join(errors))


def _contract_from_json(raw: str, *, source: str) -> dict[str, Any]:
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RemotionRegistryContractError(f"invalid Remotion registry contract: {source}") from exc
    if not isinstance(data, dict):
        raise RemotionRegistryContractError(f"{source} must be an object")
    families = data.get("families")
    if not isinstance(families, dict):
        raise RemotionRegistryContractError(f"{source} families must be an object")
    return data


def _contract_family(contract: dict[str, Any], family_id: str) -> dict[str, Any] | None:
    families = contract.get("families")
    if not isinstance(families, dict):
        return None
    family = families.get(family_id)
    return family if isinstance(family, dict) else None


def _contract_patterns(contract_family: dict[str, Any]) -> tuple[str, ...]:
    patterns = contract_family.get("patterns")
    if not isinstance(patterns, dict):
        return ()
    return tuple(key for key in patterns if isinstance(key, str) and key.strip())


def _text(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()
