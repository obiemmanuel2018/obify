"""Load an episode or channel character registry without provider coupling."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from obify.domain import CharacterProfile, CharacterRegistry


class CharacterRegistryError(ValueError):
    """Raised when a character registry cannot be trusted as production input."""


def load_character_registry(project_root: Path, configured: object = None) -> CharacterRegistry:
    """Load `characters.yaml`, or an explicitly supplied merged config mapping."""

    raw = configured
    if raw is None:
        path = Path(project_root) / "characters.yaml"
        if not path.exists():
            return CharacterRegistry()
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            raise CharacterRegistryError(f"could not parse {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise CharacterRegistryError("characters must be a mapping")
    entries = raw.get("characters", raw)
    entries = _normalize_character_entries(entries)
    if not isinstance(entries, dict):
        raise CharacterRegistryError("characters must be a mapping of character ids")

    profiles = tuple(
        _profile(project_root, character_id, value)
        for character_id, value in entries.items()
    )
    ids = [profile.character_id for profile in profiles]
    if len(ids) != len(set(ids)):
        raise CharacterRegistryError("character ids must be unique")
    return CharacterRegistry(characters=profiles)


def _normalize_character_entries(raw: object) -> object:
    if not isinstance(raw, list):
        return raw
    if not raw:
        return {}
    entries: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise CharacterRegistryError("characters list items must be mappings")
        character_id = item.get("id") or item.get("character_id")
        if not isinstance(character_id, str) or not character_id.strip():
            raise CharacterRegistryError(f"characters list item {index} must include id")
        entries[character_id.strip()] = {
            str(key): value
            for key, value in item.items()
            if key not in {"id", "character_id"}
        }
    return entries


def _profile(project_root: Path, character_id: object, raw: object) -> CharacterProfile:
    if not isinstance(character_id, str) or not character_id.strip():
        raise CharacterRegistryError("character ids must be non-empty strings")
    if not isinstance(raw, dict):
        raise CharacterRegistryError(f"character {character_id!r} must be a mapping")
    unknown = sorted(
        set(raw)
        - {
            "lock",
            "reference_images",
            "reference_set_id",
            "description",
            "traits",
            "wardrobe",
            "age",
            "setting",
            "approved",
            "source",
            "reference_count",
            "reference_styles",
        }
    )
    if unknown:
        raise CharacterRegistryError(f"character {character_id!r} contains unsupported key(s): {', '.join(unknown)}")
    lock = raw.get("lock", "soft")
    if lock not in {"none", "soft", "high"}:
        raise CharacterRegistryError(f"character {character_id!r}.lock must be none, soft, or high")
    references = raw.get("reference_images", ())
    if not isinstance(references, (list, tuple)) or not all(isinstance(value, str) and value.strip() for value in references):
        raise CharacterRegistryError(f"character {character_id!r}.reference_images must be a list of paths")
    normalized = tuple(_relative_or_absolute(project_root, value) for value in references)
    missing = tuple(path for path in normalized if not Path(path).is_file())
    if missing:
        raise CharacterRegistryError(
            f"character {character_id!r} has missing reference image(s): {', '.join(missing)}"
        )
    reference_set_id = raw.get("reference_set_id")
    description = raw.get("description")
    if reference_set_id is not None and (not isinstance(reference_set_id, str) or not reference_set_id.strip()):
        raise CharacterRegistryError(f"character {character_id!r}.reference_set_id must be a non-empty string")
    if description is not None and (not isinstance(description, str) or not description.strip()):
        raise CharacterRegistryError(f"character {character_id!r}.description must be a non-empty string")
    traits = raw.get("traits", ())
    if isinstance(traits, str):
        traits = (traits,)
    if not isinstance(traits, (list, tuple)) or not all(isinstance(value, str) and value.strip() for value in traits):
        raise CharacterRegistryError(f"character {character_id!r}.traits must be a list of strings")
    wardrobe = raw.get("wardrobe")
    age = raw.get("age")
    setting = raw.get("setting")
    source = raw.get("source", "configured")
    approved = raw.get("approved")
    reference_count = raw.get("reference_count", 1)
    if not isinstance(reference_count, int) or reference_count < 1 or reference_count > 6:
        raise CharacterRegistryError(f"character {character_id!r}.reference_count must be an integer from 1 to 6")
    reference_styles = raw.get("reference_styles", ())
    if isinstance(reference_styles, str):
        reference_styles = (reference_styles,)
    if not isinstance(reference_styles, (list, tuple)) or not all(
        isinstance(value, str) and value.strip() for value in reference_styles
    ):
        raise CharacterRegistryError(f"character {character_id!r}.reference_styles must be a list of strings")
    if wardrobe is not None and (not isinstance(wardrobe, str) or not wardrobe.strip()):
        raise CharacterRegistryError(f"character {character_id!r}.wardrobe must be a non-empty string")
    if age is not None and (not isinstance(age, str) or not age.strip()):
        raise CharacterRegistryError(f"character {character_id!r}.age must be a non-empty string")
    if setting is not None and (not isinstance(setting, str) or not setting.strip()):
        raise CharacterRegistryError(f"character {character_id!r}.setting must be a non-empty string")
    if not isinstance(source, str) or not source.strip():
        raise CharacterRegistryError(f"character {character_id!r}.source must be a non-empty string")
    if approved is not None and not isinstance(approved, bool):
        raise CharacterRegistryError(f"character {character_id!r}.approved must be a boolean")
    return CharacterProfile(
        character_id=character_id.strip(),
        lock=lock,
        reference_images=normalized,
        reference_set_id=reference_set_id.strip() if isinstance(reference_set_id, str) else None,
        description=description.strip() if isinstance(description, str) else None,
        traits=tuple(value.strip() for value in traits),
        wardrobe=wardrobe.strip() if isinstance(wardrobe, str) else None,
        age=age.strip() if isinstance(age, str) else None,
        setting=setting.strip() if isinstance(setting, str) else None,
        approved=bool(approved) if approved is not None else bool(normalized),
        source=source.strip(),
        reference_count=reference_count,
        reference_styles=tuple(value.strip() for value in reference_styles),
    )


def _relative_or_absolute(project_root: Path, value: str) -> str:
    path = Path(value).expanduser()
    return path.as_posix() if path.is_absolute() else (project_root / path).resolve().as_posix()
