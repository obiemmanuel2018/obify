from __future__ import annotations

from importlib.resources import files
from pathlib import Path
from typing import Any

import yaml

from obify.presentation.catalog import (
    PresentationCatalog,
    PresentationCatalogError,
    PatternImplementation,
    PatternProp,
    PatternProps,
    ScenePattern,
    StylePack,
    TemplateFamily,
)


def load_catalog(path: Path) -> PresentationCatalog:
    """Load a presentation catalog from a YAML file."""

    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise PresentationCatalogError(f"could not read presentation catalog: {path}") from exc
    except yaml.YAMLError as exc:
        raise PresentationCatalogError(f"invalid presentation catalog YAML: {path}") from exc
    return catalog_from_dict(raw, source=str(path))


def load_builtin_catalog(name: str = "documentary") -> PresentationCatalog:
    """Load a catalog distributed with Obify."""

    if not name or not all(character.isalnum() or character in {"-", "_"} for character in name):
        raise PresentationCatalogError(f"invalid built-in catalog name: {name!r}")
    resource = files("obify.presentation.catalogs").joinpath(f"{name}.yaml")
    try:
        raw = yaml.safe_load(resource.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise PresentationCatalogError(f"unknown built-in presentation catalog: {name!r}") from exc
    except yaml.YAMLError as exc:
        raise PresentationCatalogError(
            f"invalid built-in presentation catalog YAML: {name!r}"
        ) from exc
    return catalog_from_dict(raw, source=f"built-in catalog {name!r}")


def catalog_from_dict(data: Any, *, source: str = "presentation catalog") -> PresentationCatalog:
    if not isinstance(data, dict):
        raise PresentationCatalogError(f"{source} must be a mapping")
    patterns = tuple(
        _pattern_from_dict(item, source=source)
        for item in _list_of_mappings(data.get("patterns"), "patterns", source=source)
    )
    template_families = tuple(
        _family_from_dict(item, source=source)
        for item in _list_of_mappings(
            data.get("template_families"),
            "template_families",
            source=source,
        )
    )
    style_packs = tuple(
        _style_pack_from_dict(item, source=source)
        for item in _list_of_mappings(data.get("style_packs", []), "style_packs", source=source)
    )
    return PresentationCatalog(
        patterns=patterns,
        template_families=template_families,
        style_packs=style_packs,
    )


def _pattern_from_dict(data: dict[str, Any], *, source: str) -> ScenePattern:
    return ScenePattern(
        id=_required_text(data, "id", source=source),
        variants=_string_tuple(data.get("variants"), "variants", source=source),
        implementations=tuple(
            _implementation_from_dict(item, source=source)
            for item in _list_of_mappings(
                data.get("implementations", []),
                "implementations",
                source=source,
            )
        ),
        supported_asset_kinds=_string_tuple(
            data.get("supported_asset_kinds", []),
            "supported_asset_kinds",
            source=source,
        ),
        required_asset_kinds=_string_tuple(
            data.get("required_asset_kinds", []),
            "required_asset_kinds",
            source=source,
        ),
        fallback_pattern=_optional_text(
            data.get("fallback_pattern"),
            "fallback_pattern",
            source=source,
        ),
        props=_pattern_props_from_dict(
            _mapping(data.get("props", {}), "props", source=source),
            source=source,
        ),
        metadata=_mapping(data.get("metadata", {}), "metadata", source=source),
    )


def _pattern_props_from_dict(data: dict[str, Any], *, source: str) -> PatternProps:
    fields = _mapping(data.get("fields", {}), "props.fields", source=source)
    return PatternProps(
        fields={
            name: _pattern_prop_from_dict(
                _mapping(value, f"props.fields.{name}", source=source),
                source=source,
            )
            for name, value in fields.items()
        },
        additional_properties=_boolean(
            data.get("additional_properties", False),
            "props.additional_properties",
            source=source,
        ),
    )


def _pattern_prop_from_dict(data: dict[str, Any], *, source: str) -> PatternProp:
    return PatternProp(
        type=_required_text(data, "type", source=source),
        required=_boolean(data.get("required", False), "required", source=source),
        description=_optional_text(data.get("description"), "description", source=source),
    )


def _implementation_from_dict(data: dict[str, Any], *, source: str) -> PatternImplementation:
    return PatternImplementation(
        id=_required_text(data, "id", source=source),
        component=_required_text(data, "component", source=source),
        variants=_string_tuple(data.get("variants"), "variants", source=source),
        default=bool(data.get("default", False)),
        metadata=_mapping(data.get("metadata", {}), "metadata", source=source),
    )


def _family_from_dict(data: dict[str, Any], *, source: str) -> TemplateFamily:
    return TemplateFamily(
        id=_required_text(data, "id", source=source),
        patterns=_string_tuple(data.get("patterns"), "patterns", source=source),
        metadata=_mapping(data.get("metadata", {}), "metadata", source=source),
    )


def _style_pack_from_dict(data: dict[str, Any], *, source: str) -> StylePack:
    return StylePack(
        id=_required_text(data, "id", source=source),
        template_families=_string_tuple(
            data.get("template_families", []),
            "template_families",
            source=source,
        ),
        metadata=_mapping(data.get("metadata", {}), "metadata", source=source),
    )


def _list_of_mappings(value: Any, field_name: str, *, source: str) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise PresentationCatalogError(f"{source} {field_name} must be a list")
    if not all(isinstance(item, dict) for item in value):
        raise PresentationCatalogError(f"{source} {field_name} entries must be mappings")
    return value


def _mapping(value: Any, field_name: str, *, source: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise PresentationCatalogError(f"{source} {field_name} must be a mapping")
    return value


def _required_text(data: dict[str, Any], field_name: str, *, source: str) -> str:
    value = data.get(field_name)
    if not isinstance(value, str) or not value.strip():
        raise PresentationCatalogError(f"{source} {field_name} must be a non-empty string")
    return value


def _optional_text(value: Any, field_name: str, *, source: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise PresentationCatalogError(f"{source} {field_name} must be a non-empty string")
    return value


def _boolean(value: Any, field_name: str, *, source: str) -> bool:
    if not isinstance(value, bool):
        raise PresentationCatalogError(f"{source} {field_name} must be a boolean")
    return value


def _string_tuple(value: Any, field_name: str, *, source: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise PresentationCatalogError(f"{source} {field_name} must be a list of strings")
    return tuple(value)
