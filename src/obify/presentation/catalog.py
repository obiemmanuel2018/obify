from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class PresentationCatalogError(ValueError):
    pass


@dataclass(frozen=True)
class ScenePattern:
    """A registered semantic composition pattern and its selectable variants."""

    id: str
    variants: tuple[str, ...]
    supported_asset_kinds: tuple[str, ...] = ()
    required_asset_kinds: tuple[str, ...] = ()
    fallback_pattern: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.id, "scene pattern id")
        _require_nonempty_unique_text(self.variants, f"scene pattern {self.id!r} variants")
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
