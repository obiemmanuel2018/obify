from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import Iterable, Mapping

from obify.presentation.catalog import (
    PresentationCatalog,
    ScenePattern,
    StylePack,
    TemplateFamily,
)
from obify.presentation.history import PresentationHistory
from obify.presentation.models import (
    PresentationError,
    PresentationIntent,
    PresentationPlan,
    ResolvedScenePresentation,
    ScenePresentationIntent,
)


class PresentationCompilerError(PresentationError):
    pass


@dataclass(frozen=True)
class SceneAssetInventory:
    scene_id: str
    kinds: frozenset[str]

    def __post_init__(self) -> None:
        _require_text(self.scene_id, "scene asset inventory scene_id")
        for kind in self.kinds:
            _require_text(kind, "scene asset inventory kind")


def compile_presentation_plan(
    intent: PresentationIntent,
    catalog: PresentationCatalog,
    *,
    scene_assets: Mapping[str, Iterable[str]] | None = None,
    history: PresentationHistory | None = None,
    seed: str,
) -> PresentationPlan:
    """Resolve semantic intent into a reproducible renderer-independent plan."""

    _require_text(seed, "presentation seed")
    family = _required_family(catalog, intent.treatment.template_family)
    _required_style_pack(catalog, intent.treatment.style_pack, family=family)
    assets_by_scene = _normalize_assets(scene_assets or {})
    recent_usage = (history or PresentationHistory()).pattern_usage(recent_episodes=5)
    episode_usage: dict[str, int] = {}
    resolved: list[ResolvedScenePresentation] = []
    previous_pattern: str | None = None

    for scene in intent.scenes:
        assets = assets_by_scene.get(scene.scene_id, frozenset())
        pattern, resolution = _resolve_pattern(
            scene,
            catalog,
            family,
            assets=assets,
            previous_pattern=previous_pattern,
            episode_usage=episode_usage,
            recent_usage=recent_usage,
            seed=seed,
        )
        implementation = _resolve_implementation(pattern, scene.implementation)
        variant = _stable_choice(
            implementation.variants,
            seed,
            scene.scene_id,
            pattern.id,
            implementation.id,
        )
        resolved.append(
            ResolvedScenePresentation(
                scene_id=scene.scene_id,
                pattern=pattern.id,
                implementation=implementation.id,
                variant=variant,
                intensity=scene.intensity,
                props=scene.props,
                metadata={
                    "requested_pattern": scene.pattern,
                    "requested_implementation": scene.implementation,
                    "resolution": resolution,
                    "available_asset_kinds": sorted(assets),
                    "purpose": scene.purpose,
                },
            )
        )
        episode_usage[pattern.id] = episode_usage.get(pattern.id, 0) + 1
        previous_pattern = pattern.id

    return PresentationPlan(
        version=1,
        template_family=family.id,
        style_pack=intent.treatment.style_pack,
        seed=seed,
        scenes=tuple(resolved),
        metadata={
            "compiler": "deterministic-v1",
            "recent_pattern_usage": dict(sorted(recent_usage.items())),
            "episode_pattern_usage": dict(sorted(episode_usage.items())),
        },
    )


def _resolve_pattern(
    scene: ScenePresentationIntent,
    catalog: PresentationCatalog,
    family: TemplateFamily,
    *,
    assets: frozenset[str],
    previous_pattern: str | None,
    episode_usage: Mapping[str, int],
    recent_usage: Mapping[str, int],
    seed: str,
) -> tuple[ScenePattern, str]:
    requested = catalog.pattern(scene.pattern) if scene.pattern is not None else None
    if requested is not None and requested.id in family.patterns:
        pattern = _follow_asset_fallback(requested, catalog, assets=assets)
        if (
            pattern is not None
            and pattern.id in family.patterns
            and _within_episode_limit(pattern, episode_usage)
            and not _overused_by_recent_history(
                pattern,
                catalog,
                family,
                assets=assets,
                previous_pattern=previous_pattern,
                episode_usage=episode_usage,
                recent_usage=recent_usage,
            )
        ):
            if pattern.id != previous_pattern or not _has_alternative(
                catalog,
                family,
                assets=assets,
                previous_pattern=previous_pattern,
                episode_usage=episode_usage,
            ):
                resolution = "requested" if pattern.id == requested.id else "asset_fallback"
                return pattern, resolution

    candidates = _eligible_patterns(
        catalog,
        family,
        assets=assets,
        previous_pattern=previous_pattern,
        episode_usage=episode_usage,
    )
    if not candidates:
        candidates = _eligible_patterns(
            catalog,
            family,
            assets=assets,
            previous_pattern=None,
            episode_usage=episode_usage,
        )
    if not candidates:
        raise PresentationCompilerError(
            f"scene {scene.scene_id!r} has no compatible presentation pattern"
        )
    candidates.sort(
        key=lambda pattern: (
            recent_usage.get(pattern.id, 0),
            episode_usage.get(pattern.id, 0),
            _stable_rank(seed, scene.scene_id, pattern.id),
        )
    )
    if scene.pattern is None:
        resolution = "selected"
    elif requested is None or requested.id not in family.patterns:
        resolution = "unsupported_pattern_fallback"
    elif not _supports_assets(requested, assets):
        resolution = "asset_fallback"
    else:
        resolution = "variation_fallback"
    return candidates[0], resolution


def _eligible_patterns(
    catalog: PresentationCatalog,
    family: TemplateFamily,
    *,
    assets: frozenset[str],
    previous_pattern: str | None,
    episode_usage: Mapping[str, int],
) -> list[ScenePattern]:
    return [
        pattern
        for pattern_id in family.patterns
        if (pattern := catalog.pattern(pattern_id)) is not None
        and _supports_assets(pattern, assets)
        and _within_episode_limit(pattern, episode_usage)
        and pattern.id != previous_pattern
    ]


def _has_alternative(
    catalog: PresentationCatalog,
    family: TemplateFamily,
    *,
    assets: frozenset[str],
    previous_pattern: str | None,
    episode_usage: Mapping[str, int],
) -> bool:
    return bool(
        _eligible_patterns(
            catalog,
            family,
            assets=assets,
            previous_pattern=previous_pattern,
            episode_usage=episode_usage,
        )
    )


def _follow_asset_fallback(
    pattern: ScenePattern,
    catalog: PresentationCatalog,
    *,
    assets: frozenset[str],
) -> ScenePattern | None:
    current = pattern
    visited: set[str] = set()
    while current.id not in visited:
        visited.add(current.id)
        if _supports_assets(current, assets):
            return current
        if current.fallback_pattern is None:
            return None
        fallback = catalog.pattern(current.fallback_pattern)
        if fallback is None:
            return None
        current = fallback
    return None


def _supports_assets(pattern: ScenePattern, assets: frozenset[str]) -> bool:
    return set(pattern.required_asset_kinds).issubset(assets)


def _within_episode_limit(
    pattern: ScenePattern,
    episode_usage: Mapping[str, int],
) -> bool:
    limit = pattern.metadata.get("max_uses_per_episode")
    return not isinstance(limit, int) or episode_usage.get(pattern.id, 0) < limit


def _resolve_implementation(pattern: ScenePattern, requested: str | None):
    if requested is not None:
        match = next((item for item in pattern.implementations if item.id == requested), None)
        if match is not None:
            return match
    return pattern.default_implementation()


def _overused_by_recent_history(
    pattern: ScenePattern,
    catalog: PresentationCatalog,
    family: TemplateFamily,
    *,
    assets: frozenset[str],
    previous_pattern: str | None,
    episode_usage: Mapping[str, int],
    recent_usage: Mapping[str, int],
) -> bool:
    usage = recent_usage.get(pattern.id, 0)
    if usage < 2:
        return False
    alternatives = [
        candidate
        for candidate in _eligible_patterns(
            catalog,
            family,
            assets=assets,
            previous_pattern=previous_pattern,
            episode_usage=episode_usage,
        )
        if candidate.id != pattern.id
    ]
    return any(recent_usage.get(candidate.id, 0) < usage for candidate in alternatives)


def _normalize_assets(
    scene_assets: Mapping[str, Iterable[str]],
) -> dict[str, frozenset[str]]:
    normalized: dict[str, frozenset[str]] = {}
    for scene_id, kinds in scene_assets.items():
        inventory = SceneAssetInventory(scene_id=scene_id, kinds=frozenset(kinds))
        normalized[inventory.scene_id] = inventory.kinds
    return normalized


def _required_family(catalog: PresentationCatalog, family_id: str) -> TemplateFamily:
    family = catalog.template_family(family_id)
    if family is None:
        raise PresentationCompilerError(f"unknown template family: {family_id}")
    return family


def _required_style_pack(
    catalog: PresentationCatalog,
    style_pack_id: str,
    *,
    family: TemplateFamily,
) -> StylePack:
    style_pack = catalog.style_pack(style_pack_id)
    if style_pack is None:
        raise PresentationCompilerError(f"unknown style pack: {style_pack_id}")
    if style_pack.template_families and family.id not in style_pack.template_families:
        raise PresentationCompilerError(
            f"style pack {style_pack.id} does not support template family {family.id}"
        )
    return style_pack


def _stable_choice(values: tuple[str, ...], *parts: str) -> str:
    return values[_stable_rank(*parts) % len(values)]


def _stable_rank(*parts: str) -> int:
    payload = "\0".join(parts).encode("utf-8")
    return int.from_bytes(sha256(payload).digest()[:8], "big")


def _require_text(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise PresentationCompilerError(f"{field_name} must be a non-empty string")
