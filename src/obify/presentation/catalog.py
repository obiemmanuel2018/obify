from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class PresentationCatalogError(ValueError):
    pass


@dataclass(frozen=True)
class PatternProp:
    """One semantic renderer-controlled value accepted by a pattern."""

    type: str
    required: bool = False
    description: str | None = None

    def __post_init__(self) -> None:
        if self.type not in {"string", "number_or_string", "string_list"}:
            raise PresentationCatalogError(f"unsupported pattern prop type: {self.type!r}")
        if self.description is not None:
            _require_text(self.description, "pattern prop description")

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "type": self.type,
            "required": self.required,
        }
        if self.description is not None:
            data["description"] = self.description
        return data


@dataclass(frozen=True)
class PatternProps:
    """Bounded semantic props accepted by one scene pattern."""

    fields: dict[str, PatternProp] = field(default_factory=dict)
    additional_properties: bool = False

    def __post_init__(self) -> None:
        for name in self.fields:
            _require_text(name, "pattern prop name")

    def to_dict(self) -> dict[str, Any]:
        return {
            "additional_properties": self.additional_properties,
            "fields": {
                name: prop.to_dict()
                for name, prop in self.fields.items()
            },
        }


@dataclass(frozen=True)
class PatternImplementation:
    """A renderer implementation available for one semantic scene pattern."""

    id: str
    component: str
    variants: tuple[str, ...]
    default: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.id, "pattern implementation id")
        _require_text(self.component, f"pattern implementation {self.id!r} component")
        _require_nonempty_unique_text(
            self.variants,
            f"pattern implementation {self.id!r} variants",
        )


@dataclass(frozen=True)
class ScenePattern:
    """A registered semantic composition pattern and its selectable variants."""

    id: str
    variants: tuple[str, ...]
    implementations: tuple[PatternImplementation, ...] = ()
    supported_asset_kinds: tuple[str, ...] = ()
    required_asset_kinds: tuple[str, ...] = ()
    fallback_pattern: str | None = None
    props: PatternProps = field(default_factory=PatternProps)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.id, "scene pattern id")
        _require_nonempty_unique_text(self.variants, f"scene pattern {self.id!r} variants")
        _require_unique_ids(
            self.implementations,
            f"scene pattern {self.id!r} implementation",
        )
        default_count = sum(1 for item in self.implementations if item.default)
        if default_count > 1:
            raise PresentationCatalogError(
                f"scene pattern {self.id!r} has multiple default implementations"
            )
        _require_unique_text(
            self.supported_asset_kinds,
            f"scene pattern {self.id!r} supported_asset_kinds",
        )
        _require_unique_text(
            self.required_asset_kinds,
            f"scene pattern {self.id!r} required_asset_kinds",
        )
        unsupported = sorted(set(self.required_asset_kinds) - set(self.supported_asset_kinds))
        if unsupported:
            raise PresentationCatalogError(
                f"scene pattern {self.id!r} requires unsupported asset kinds: "
                f"{', '.join(unsupported)}"
            )
        if self.fallback_pattern is not None:
            _require_text(
                self.fallback_pattern,
                f"scene pattern {self.id!r} fallback_pattern",
            )

    def default_implementation(self) -> PatternImplementation:
        if self.implementations:
            return next((item for item in self.implementations if item.default), self.implementations[0])
        return PatternImplementation(
            id="custom",
            component=self.id,
            variants=self.variants,
            default=True,
        )


@dataclass(frozen=True)
class TemplateFamily:
    """A genre-level family that permits a bounded set of scene patterns."""

    id: str
    patterns: tuple[str, ...]
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.id, "template family id")
        _require_nonempty_unique_text(
            self.patterns,
            f"template family {self.id!r} patterns",
        )


@dataclass(frozen=True)
class StylePack:
    """A channel or series identity that can be applied to template families."""

    id: str
    template_families: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.id, "style pack id")
        _require_unique_text(
            self.template_families,
            f"style pack {self.id!r} template_families",
        )


@dataclass(frozen=True)
class PresentationCatalog:
    """Registered presentation vocabulary available to the compiler."""

    patterns: tuple[ScenePattern, ...]
    template_families: tuple[TemplateFamily, ...]
    style_packs: tuple[StylePack, ...] = ()

    def __post_init__(self) -> None:
        pattern_ids = _require_unique_ids(self.patterns, "scene pattern")
        family_ids = _require_unique_ids(self.template_families, "template family")
        _require_unique_ids(self.style_packs, "style pack")

        for pattern in self.patterns:
            if (
                pattern.fallback_pattern is not None
                and pattern.fallback_pattern not in pattern_ids
            ):
                raise PresentationCatalogError(
                    f"scene pattern {pattern.id!r} references unknown fallback "
                    f"{pattern.fallback_pattern!r}"
                )
        for family in self.template_families:
            missing = sorted(set(family.patterns) - pattern_ids)
            if missing:
                raise PresentationCatalogError(
                    f"template family {family.id!r} references unknown patterns: "
                    f"{', '.join(missing)}"
                )
        for style_pack in self.style_packs:
            missing = sorted(set(style_pack.template_families) - family_ids)
            if missing:
                raise PresentationCatalogError(
                    f"style pack {style_pack.id!r} references unknown template "
                    f"families: {', '.join(missing)}"
                )

    def pattern(self, pattern_id: str) -> ScenePattern | None:
        return next((item for item in self.patterns if item.id == pattern_id), None)

    def template_family(self, family_id: str) -> TemplateFamily | None:
        return next(
            (item for item in self.template_families if item.id == family_id),
            None,
        )

    def style_pack(self, style_pack_id: str) -> StylePack | None:
        return next(
            (item for item in self.style_packs if item.id == style_pack_id),
            None,
        )


def _require_text(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise PresentationCatalogError(f"{field_name} must be a non-empty string")


def _require_unique_text(values: tuple[str, ...], field_name: str) -> None:
    seen: set[str] = set()
    for value in values:
        _require_text(value, field_name)
        if value in seen:
            raise PresentationCatalogError(f"{field_name} contains duplicate {value!r}")
        seen.add(value)


def _require_nonempty_unique_text(values: tuple[str, ...], field_name: str) -> None:
    if not values:
        raise PresentationCatalogError(f"{field_name} must not be empty")
    _require_unique_text(values, field_name)


def _require_unique_ids(values: tuple[Any, ...], item_name: str) -> set[str]:
    seen: set[str] = set()
    for value in values:
        if value.id in seen:
            raise PresentationCatalogError(f"duplicate {item_name} id: {value.id!r}")
        seen.add(value.id)
    return seen
