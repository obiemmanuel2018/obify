from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class AssetDirection:
    prompt: str | None = None
    text: str | None = None
    duration: str | None = None
    provider: str | None = None
    model: str | None = None
    notes: str | None = None


@dataclass(frozen=True)
class SceneIntelligence:
    id: str
    title: str
    duration: str | None
    voiceover: AssetDirection
    characters: tuple[str, ...] = ()
    still: AssetDirection | None = None
    motion: AssetDirection | None = None
    music: AssetDirection | None = None
    sfx: AssetDirection | None = None
    notes: str | None = None
    continuity: str | None = None


@dataclass(frozen=True)
class CharacterIntelligence:
    id: str
    name: str
    role: str | None = None
    description: str | None = None
    visual_traits: dict[str, Any] = field(default_factory=dict)
    reference_prompt: str | None = None
    lock_strength: str = "high"


@dataclass(frozen=True)
class IntelligenceMetadata:
    planner: str = "obify intelligent planner"
    planner_mode: str = "intelligent"
    model: str | None = None
    provider: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class IntelligenceResult:
    title: str | None
    slug: str | None
    production_style: str | None
    scenes: tuple[SceneIntelligence, ...]
    characters: tuple[CharacterIntelligence, ...] = ()
    metadata: IntelligenceMetadata = field(default_factory=IntelligenceMetadata)


def intelligence_result_from_dict(data: dict[str, Any]) -> IntelligenceResult:
    if not isinstance(data, dict):
        raise ValueError("intelligence result must be an object")
    scenes = data.get("scenes")
    if not isinstance(scenes, list):
        raise ValueError("intelligence result must contain a scenes list")
    metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    characters = data.get("characters") or []
    if not isinstance(characters, list):
        raise ValueError("intelligence result characters must be a list when provided")
    return IntelligenceResult(
        title=_optional_str(data.get("title")),
        slug=_optional_str(data.get("slug")),
        production_style=_optional_str(data.get("production_style")),
        characters=tuple(_character_from_dict(character) for character in characters),
        scenes=tuple(_scene_from_dict(scene) for scene in scenes),
        metadata=IntelligenceMetadata(
            planner=_optional_str(metadata.get("planner")) or "obify intelligent planner",
            planner_mode=_optional_str(metadata.get("planner_mode")) or "intelligent",
            model=_optional_str(metadata.get("model")),
            provider=_optional_str(metadata.get("provider")),
            raw=metadata,
        ),
    )


def _character_from_dict(data: Any) -> CharacterIntelligence:
    if not isinstance(data, dict):
        raise ValueError("each intelligence character must be an object")
    visual_traits = data.get("visual_traits") or {}
    if not isinstance(visual_traits, dict):
        raise ValueError("character visual_traits must be an object")
    return CharacterIntelligence(
        id=_required_str(data, "id"),
        name=_required_str(data, "name"),
        role=_optional_str(data.get("role")),
        description=_optional_str(data.get("description")),
        visual_traits=visual_traits,
        reference_prompt=_optional_str(data.get("reference_prompt")),
        lock_strength=_optional_str(data.get("lock_strength")) or "high",
    )


def _scene_from_dict(data: Any) -> SceneIntelligence:
    if not isinstance(data, dict):
        raise ValueError("each intelligence scene must be an object")
    return SceneIntelligence(
        id=_required_str(data, "id"),
        title=_required_str(data, "title"),
        duration=_optional_str(data.get("duration")),
        voiceover=_asset_from_dict(data.get("voiceover"), "voiceover"),
        characters=_string_tuple(data.get("characters")),
        still=_optional_asset_from_dict(data.get("still"), "still"),
        motion=_optional_asset_from_dict(data.get("motion"), "motion"),
        music=_optional_asset_from_dict(data.get("music"), "music"),
        sfx=_optional_asset_from_dict(data.get("sfx"), "sfx"),
        notes=_optional_str(data.get("notes")),
        continuity=_optional_str(data.get("continuity")),
    )


def _optional_asset_from_dict(data: Any, name: str) -> AssetDirection | None:
    if data is None:
        return None
    return _asset_from_dict(data, name)


def _asset_from_dict(data: Any, name: str) -> AssetDirection:
    if not isinstance(data, dict):
        raise ValueError(f"{name} direction must be an object")
    return AssetDirection(
        prompt=_optional_str(data.get("prompt")),
        text=_optional_str(data.get("text")),
        duration=_optional_str(data.get("duration")),
        provider=_optional_str(data.get("provider")),
        model=_optional_str(data.get("model")),
        notes=_optional_str(data.get("notes")),
    )


def _required_str(data: dict[str, Any], key: str) -> str:
    value = _optional_str(data.get(key))
    if value is None:
        raise ValueError(f"intelligence result must contain non-empty {key!r}")
    return value


def _optional_str(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _string_tuple(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return tuple(part.strip() for part in value.split(",") if part.strip())
    if isinstance(value, list):
        return tuple(item.strip() for item in value if isinstance(item, str) and item.strip())
    return ()
