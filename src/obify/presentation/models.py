from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal


PresentationIntensity = Literal["restrained", "low", "medium", "high"]


class PresentationError(ValueError):
    pass


@dataclass(frozen=True)
class EpisodeTreatment:
    """Semantic episode-level direction before a renderer resolves components."""

    template_family: str
    style_pack: str
    mood: str | None = None
    visual_rhythm: str | None = None
    motif: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.template_family, "treatment template_family")
        _require_text(self.style_pack, "treatment style_pack")

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(_jsonable(asdict(self)))


@dataclass(frozen=True)
class ScenePresentationIntent:
    """Renderer-independent design intent for one production scene."""

    scene_id: str
    pattern: str | None = None
    implementation: str | None = None
    intensity: PresentationIntensity = "medium"
    purpose: str | None = None
    props: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.scene_id, "scene presentation intent scene_id")
        if self.pattern is not None:
            _require_text(self.pattern, "scene presentation intent pattern")
        if self.implementation is not None:
            _require_text(self.implementation, "scene presentation intent implementation")
        _require_intensity(self.intensity)

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(_jsonable(asdict(self)))


@dataclass(frozen=True)
class PresentationIntent:
    """Bounded semantic input for deterministic presentation compilation."""

    version: int
    treatment: EpisodeTreatment
    scenes: tuple[ScenePresentationIntent, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_positive_int(self.version, "presentation intent version")
        _require_unique_scene_ids(self.scenes, "presentation intent")

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(_jsonable(asdict(self)))


@dataclass(frozen=True)
class ResolvedScenePresentation:
    """Validated pattern selection ready for renderer-specific translation."""

    scene_id: str
    pattern: str
    variant: str
    implementation: str = "custom"
    intensity: PresentationIntensity = "medium"
    props: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.scene_id, "resolved scene presentation scene_id")
        _require_text(self.pattern, "resolved scene presentation pattern")
        _require_text(self.implementation, "resolved scene presentation implementation")
        _require_text(self.variant, "resolved scene presentation variant")
        _require_intensity(self.intensity)

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(_jsonable(asdict(self)))


@dataclass(frozen=True)
class PresentationPlan:
    """Renderer-independent visual composition contract for one episode."""

    version: int
    template_family: str
    style_pack: str
    seed: str
    scenes: tuple[ResolvedScenePresentation, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_positive_int(self.version, "presentation plan version")
        _require_text(self.template_family, "presentation plan template_family")
        _require_text(self.style_pack, "presentation plan style_pack")
        _require_text(self.seed, "presentation plan seed")
        _require_unique_scene_ids(self.scenes, "presentation plan")

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(_jsonable(asdict(self)))


def _require_text(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise PresentationError(f"{field_name} must be a non-empty string")


def _require_positive_int(value: int, field_name: str) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise PresentationError(f"{field_name} must be a positive integer")


def _require_intensity(value: str) -> None:
    if value not in {"restrained", "low", "medium", "high"}:
        raise PresentationError(f"unsupported presentation intensity: {value!r}")


def _require_unique_scene_ids(scenes: tuple[Any, ...], contract: str) -> None:
    seen: set[str] = set()
    for scene in scenes:
        if scene.scene_id in seen:
            raise PresentationError(
                f"duplicate {contract} scene assignment: {scene.scene_id!r}"
            )
        seen.add(scene.scene_id)


def _jsonable(value: Any) -> Any:
    if isinstance(value, Path):
        return value.as_posix()
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, tuple):
        return [_jsonable(item) for item in value]
    return value


def _drop_none(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _drop_none(item)
            for key, item in value.items()
            if item is not None
        }
    if isinstance(value, list):
        return [_drop_none(item) for item in value if item is not None]
    return value
