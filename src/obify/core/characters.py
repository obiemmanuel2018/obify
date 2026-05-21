from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil
from typing import Any, Literal

import yaml

from obify.core.channel import channel_dir_for_video


LockStrength = Literal["low", "medium", "high"]


class CharacterRegistryError(ValueError):
    pass


@dataclass(frozen=True)
class CharacterReference:
    id: str
    name: str | None = None
    description: str | None = None
    prompt: str | None = None
    visual_traits: dict[str, Any] | None = None
    reference_images: tuple[str, ...] = ()
    lock_strength: LockStrength = "high"
    approved: bool = False


@dataclass(frozen=True)
class CharacterRegistry:
    version: int
    characters: tuple[CharacterReference, ...]

    def by_id(self) -> dict[str, CharacterReference]:
        return {character.id: character for character in self.characters}


@dataclass(frozen=True)
class CharacterLockContext:
    character_ids: tuple[str, ...]
    lock_strength: LockStrength | None
    reference_images: tuple[str, ...]
    approved: bool

    def to_params(self) -> dict[str, Any]:
        if not self.character_ids:
            return {}
        return {
            "characters": list(self.character_ids),
            "character_lock_strength": self.lock_strength,
            "character_reference_images": list(self.reference_images),
            "character_references_approved": self.approved,
        }


@dataclass(frozen=True)
class CharacterStatusItem:
    id: str
    name: str | None
    lock_strength: LockStrength
    approved: bool
    reference_images: tuple[str, ...]
    missing_reference_images: tuple[str, ...]
    ready: bool
    next_command: str | None = None


@dataclass(frozen=True)
class CharacterStatusReport:
    video_dir: Path
    registry_path: Path
    characters: tuple[CharacterStatusItem, ...]

    @property
    def ready(self) -> bool:
        return all(item.ready for item in self.characters)


def load_character_registry(video_dir: Path) -> CharacterRegistry:
    sources = character_registry_paths(video_dir)
    merged: dict[str, CharacterReference] = {}
    for source in sources:
        if not source.exists():
            continue
        registry = _read_registry(source)
        for character in registry.characters:
            merged[character.id] = character
    return CharacterRegistry(version=1, characters=tuple(merged.values()))


def local_character_registry_path(video_dir: Path) -> Path:
    return Path(video_dir) / "inputs" / "references" / "characters.yaml"


def write_character_registry(registry: CharacterRegistry, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        yaml.safe_dump(_registry_to_dict(registry), sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    return path


def plan_character_registry(video_dir: Path) -> CharacterRegistry:
    existing = load_character_registry(video_dir)
    characters = dict(existing.by_id())
    for character_id in _planned_character_ids(video_dir):
        if character_id not in characters:
            name = _title_from_id(character_id)
            characters[character_id] = CharacterReference(
                id=character_id,
                name=name,
                prompt=_default_reference_prompt(name),
                lock_strength="high",
                approved=False,
            )
    registry = CharacterRegistry(version=1, characters=tuple(characters.values()))
    write_character_registry(registry, local_character_registry_path(video_dir))
    return registry


def inspect_character_status(video_dir: Path) -> CharacterStatusReport:
    registry = load_character_registry(video_dir)
    items = tuple(_status_item(video_dir, character) for character in registry.characters)
    return CharacterStatusReport(
        video_dir=Path(video_dir).resolve(),
        registry_path=local_character_registry_path(video_dir),
        characters=items,
    )


def approve_character_reference(
    video_dir: Path,
    character_id: str,
    *,
    candidate_path: Path | None = None,
) -> CharacterReference:
    video_dir = Path(video_dir)
    registry = load_character_registry(video_dir)
    characters = registry.by_id()
    character = characters.get(character_id)
    if character is None:
        raise CharacterRegistryError(f"unknown character: {character_id}")

    candidate = candidate_path or _candidate_path(video_dir, character_id)
    if not candidate.exists():
        raise CharacterRegistryError(f"candidate reference image missing: {candidate}")
    approved = _approved_path(video_dir, character_id)
    approved.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(candidate, approved)
    approved_rel = approved.resolve().relative_to(video_dir.resolve()).as_posix()

    updated = CharacterReference(
        id=character.id,
        name=character.name,
        description=character.description,
        prompt=character.prompt,
        visual_traits=character.visual_traits,
        reference_images=(approved_rel,),
        lock_strength=character.lock_strength,
        approved=True,
    )
    characters[character_id] = updated
    write_character_registry(
        CharacterRegistry(version=1, characters=tuple(characters.values())),
        local_character_registry_path(video_dir),
    )
    return updated


def character_reference_prompt(character: CharacterReference) -> str:
    if character.prompt:
        return character.prompt
    parts = [
        f"Character reference portrait of {character.name or _title_from_id(character.id)}.",
        character.description,
        _traits_text(character.visual_traits),
        "Neutral background, clear face, consistent wardrobe, cinematic documentary style.",
    ]
    return " ".join(part.strip() for part in parts if isinstance(part, str) and part.strip())


def character_candidate_output(video_dir: Path, character_id: str) -> Path:
    return _candidate_path(video_dir, character_id)


def character_registry_paths(video_dir: Path) -> tuple[Path, ...]:
    video_dir = Path(video_dir).resolve()
    paths: list[Path] = []
    channel_dir = channel_dir_for_video(video_dir)
    if channel_dir is not None:
        paths.append(channel_dir / "inputs" / "references" / "characters.yaml")
    paths.extend(
        [
            video_dir / "inputs" / "references" / "characters.yaml",
            video_dir / "characters.yaml",
        ]
    )
    return tuple(paths)


def character_lock_context(
    video_dir: Path,
    character_ids: list[str] | tuple[str, ...],
    *,
    registry: CharacterRegistry | None = None,
) -> CharacterLockContext:
    ids = _dedupe_ids(character_ids)
    if not ids:
        return CharacterLockContext((), None, (), True)

    registry = registry or load_character_registry(video_dir)
    by_id = registry.by_id()
    references: list[str] = []
    strengths: list[LockStrength] = []
    approved = True
    missing: list[str] = []

    for character_id in ids:
        character = by_id.get(character_id)
        if character is None:
            missing.append(character_id)
            approved = False
            continue
        strengths.append(character.lock_strength)
        approved = approved and character.approved
        for image in character.reference_images:
            resolved = _resolve_reference_path(video_dir, image)
            references.append(resolved.as_posix())
            if not resolved.exists():
                approved = False

    strength = _strongest_lock(strengths)
    if missing:
        approved = False
    return CharacterLockContext(
        character_ids=ids,
        lock_strength=strength,
        reference_images=tuple(references),
        approved=approved,
    )


def assert_character_lock_ready(video_dir: Path, context: CharacterLockContext) -> None:
    if not context.character_ids:
        return
    if not context.approved:
        raise CharacterRegistryError(
            "character references are not approved or are missing for: "
            + ", ".join(context.character_ids)
        )
    if context.lock_strength == "high" and not context.reference_images:
        raise CharacterRegistryError(
            "high character lock requires at least one approved reference image for: "
            + ", ".join(context.character_ids)
        )
    missing = [
        image
        for image in context.reference_images
        if not Path(image).exists()
    ]
    if missing:
        raise CharacterRegistryError(
            "character reference images are missing: " + ", ".join(missing)
        )


def _read_registry(path: Path) -> CharacterRegistry:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise CharacterRegistryError(f"{path}: character registry must be a mapping")
    characters = raw.get("characters") or []
    if not isinstance(characters, list):
        raise CharacterRegistryError(f"{path}: characters must be a list")
    return CharacterRegistry(
        version=int(raw.get("version", 1)),
        characters=tuple(_character_from_dict(path, item) for item in characters),
    )


def _character_from_dict(path: Path, data: Any) -> CharacterReference:
    if not isinstance(data, dict):
        raise CharacterRegistryError(f"{path}: each character must be a mapping")
    character_id = _required_str(path, data, "id")
    lock_strength = data.get("lock_strength", "high")
    if lock_strength not in {"low", "medium", "high"}:
        raise CharacterRegistryError(
            f"{path}: character {character_id!r} has unsupported lock_strength {lock_strength!r}"
        )
    images = data.get("reference_images") or []
    if isinstance(images, str):
        images = [images]
    if not isinstance(images, list) or any(not isinstance(item, str) for item in images):
        raise CharacterRegistryError(
            f"{path}: character {character_id!r} reference_images must be strings"
        )
    visual_traits = data.get("visual_traits")
    if visual_traits is not None and not isinstance(visual_traits, dict):
        raise CharacterRegistryError(
            f"{path}: character {character_id!r} visual_traits must be a mapping"
        )
    return CharacterReference(
        id=character_id,
        name=_optional_str(data.get("name")),
        description=_optional_str(data.get("description")),
        visual_traits=visual_traits,
        prompt=_optional_str(data.get("prompt")),
        reference_images=tuple(image.strip() for image in images if image.strip()),
        lock_strength=lock_strength,
        approved=bool(data.get("approved", False)),
    )


def _resolve_reference_path(video_dir: Path, value: str) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path.resolve()
    video_path = (Path(video_dir) / path).resolve()
    if video_path.exists():
        return video_path
    channel_dir = channel_dir_for_video(video_dir)
    if channel_dir is not None:
        channel_path = (channel_dir / path).resolve()
        if channel_path.exists():
            return channel_path
    return video_path


def _strongest_lock(values: list[LockStrength]) -> LockStrength | None:
    if not values:
        return None
    order = {"low": 0, "medium": 1, "high": 2}
    return max(values, key=lambda value: order[value])


def _dedupe_ids(values: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    seen: set[str] = set()
    ids: list[str] = []
    for value in values:
        if not isinstance(value, str):
            continue
        normalized = value.strip()
        if normalized and normalized not in seen:
            ids.append(normalized)
            seen.add(normalized)
    return tuple(ids)


def _required_str(path: Path, data: dict[str, Any], key: str) -> str:
    value = _optional_str(data.get(key))
    if value is None:
        raise CharacterRegistryError(f"{path}: character must contain non-empty {key!r}")
    return value


def _optional_str(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _registry_to_dict(registry: CharacterRegistry) -> dict[str, Any]:
    return {
        "version": registry.version,
        "characters": [_character_to_dict(character) for character in registry.characters],
    }


def _character_to_dict(character: CharacterReference) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": character.id,
        "name": character.name,
        "description": character.description,
        "prompt": character.prompt,
        "visual_traits": character.visual_traits,
        "reference_images": list(character.reference_images),
        "lock_strength": character.lock_strength,
        "approved": character.approved,
    }
    return {key: value for key, value in data.items() if value not in (None, [], {})}


def _planned_character_ids(video_dir: Path) -> tuple[str, ...]:
    plan_path = Path(video_dir) / "cache" / "planning" / "plan.json"
    if plan_path.exists():
        from obify.planning.models import load_plan_json

        plan = load_plan_json(plan_path)
        return _dedupe_ids([character for scene in plan.scenes for character in scene.characters])

    script_path = Path(video_dir) / "script.md"
    if script_path.exists():
        from obify.planning.script import parse_script_file

        document = parse_script_file(script_path)
        return _dedupe_ids([character for scene in document.scenes for character in scene.characters])
    return ()


def _status_item(video_dir: Path, character: CharacterReference) -> CharacterStatusItem:
    missing = []
    for image in character.reference_images:
        resolved = _resolve_reference_path(video_dir, image)
        if not resolved.exists():
            missing.append(image)
    ready = character.approved and not missing
    if character.lock_strength == "high" and not character.reference_images:
        ready = False
    next_command = None
    if not character.reference_images:
        next_command = f"obify characters generate {video_dir}"
    elif not character.approved or missing:
        next_command = f"obify characters approve {video_dir} {character.id}"
    return CharacterStatusItem(
        id=character.id,
        name=character.name,
        lock_strength=character.lock_strength,
        approved=character.approved,
        reference_images=character.reference_images,
        missing_reference_images=tuple(missing),
        ready=ready,
        next_command=next_command,
    )


def _candidate_path(video_dir: Path, character_id: str) -> Path:
    return Path(video_dir) / "assets" / "references" / "characters" / character_id / "candidate.png"


def _approved_path(video_dir: Path, character_id: str) -> Path:
    return Path(video_dir) / "assets" / "references" / "characters" / character_id / "approved.png"


def _title_from_id(value: str) -> str:
    return " ".join(part.capitalize() for part in value.replace("_", "-").split("-") if part)


def _default_reference_prompt(name: str) -> str:
    return (
        f"Character reference portrait of {name}. Neutral background, clear face, "
        "consistent wardrobe, cinematic documentary style, full production reference."
    )


def _traits_text(value: dict[str, Any] | None) -> str | None:
    if not value:
        return None
    return "; ".join(f"{key}: {item}" for key, item in value.items())
