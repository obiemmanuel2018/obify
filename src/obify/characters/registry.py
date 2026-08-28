"""Load the minimal channel and episode character profile configuration."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from obify.domain import CharacterCatalog, CharacterProfile
from obify.storage import ChannelRef


class CharacterRegistryError(ValueError):
    """Raised when the minimal character configuration is invalid."""


def load_character_catalog(project_root: Path, configured: object = None) -> CharacterCatalog:
    raw = configured if configured is not None else {}
    if not isinstance(raw, dict):
        raise CharacterRegistryError("characters must contain channel and episode mappings")
    unknown = set(raw) - {"channel", "episode", "auto_discovery"}
    if unknown:
        raise CharacterRegistryError(
            "characters only supports channel and episode profiles: " + ", ".join(sorted(unknown))
        )
    auto_discovery = raw.get("auto_discovery")
    if auto_discovery is not None and not isinstance(auto_discovery, (bool, dict)):
        raise CharacterRegistryError("characters.auto_discovery must be a boolean or mapping")
    if isinstance(auto_discovery, dict):
        unknown_auto_discovery = set(auto_discovery) - {"enabled"}
        if unknown_auto_discovery:
            raise CharacterRegistryError(
                "characters.auto_discovery only supports enabled: "
                + ", ".join(sorted(unknown_auto_discovery))
            )
        if "enabled" in auto_discovery and not isinstance(auto_discovery["enabled"], bool):
            raise CharacterRegistryError("characters.auto_discovery.enabled must be a boolean")
    profiles: list[CharacterProfile] = []
    for scope in ("channel", "episode"):
        entries = raw.get(scope) or {}
        if not isinstance(entries, dict):
            raise CharacterRegistryError(f"characters.{scope} must be a mapping")
        for character_id, value in entries.items():
            profiles.append(
                _profile(project_root, str(character_id), value, scope=scope)
            )
    ids = [profile.character_id for profile in profiles]
    if len(ids) != len(set(ids)):
        raise CharacterRegistryError("character ids must be unique across channel and episode")
    return CharacterCatalog(profiles=tuple(profiles))


def _profile(
    project_root: Path,
    character_id: str,
    raw: object,
    *,
    scope: str,
) -> CharacterProfile:
    if not character_id.strip():
        raise CharacterRegistryError("character ids must be non-empty strings")
    if not isinstance(raw, dict):
        raise CharacterRegistryError(f"character {character_id!r} must be a mapping")
    unknown = set(raw) - {"name", "visual_description", "reference_image", "aliases"}
    if unknown:
        raise CharacterRegistryError(
            f"character {character_id!r} contains unsupported key(s): {', '.join(sorted(unknown))}"
        )
    name = raw.get("name") or _display_name(character_id)
    description = raw.get("visual_description")
    if not isinstance(name, str) or not name.strip():
        raise CharacterRegistryError(f"character {character_id!r}.name must be a non-empty string")
    if not isinstance(description, str) or not description.strip():
        raise CharacterRegistryError(
            f"character {character_id!r}.visual_description is required"
        )
    aliases = raw.get("aliases")
    if aliases is not None and (
        not isinstance(aliases, list)
        or any(not isinstance(alias, str) or not alias.strip() for alias in aliases)
    ):
        raise CharacterRegistryError(
            f"character {character_id!r}.aliases must be a list of non-empty strings"
        )
    configured_reference = raw.get("reference_image")
    if configured_reference is not None and (
        not isinstance(configured_reference, str) or not configured_reference.strip()
    ):
        raise CharacterRegistryError(
            f"character {character_id!r}.reference_image must be a non-empty path"
        )
    root = _scope_root(project_root, scope)
    if configured_reference:
        explicit_path = Path(configured_reference)
        if not explicit_path.is_absolute():
            explicit_path = root / explicit_path
        if not explicit_path.is_file():
            raise CharacterRegistryError(
                f"character {character_id!r}.reference_image does not exist: "
                f"{configured_reference}"
            )
    reference = (
        _resolve_reference(root, configured_reference)
        if configured_reference
        else _generated_reference(root, character_id)
    )
    return CharacterProfile(
        character_id=character_id.strip(),
        name=name.strip(),
        visual_description=description.strip(),
        scope=scope,  # type: ignore[arg-type]
        reference_image=reference,
        source="configured",
        aliases=tuple(alias.strip() for alias in aliases or ()),
    )


def _scope_root(project_root: Path, scope: str) -> Path:
    if scope == "channel":
        channel = ChannelRef.from_episode_root(project_root)
        return channel.root if channel is not None else project_root
    return project_root


def _resolve_reference(root: Path, value: str) -> str:
    path = Path(value)
    return str(path if path.is_absolute() else root / path)


def _generated_reference(root: Path, character_id: str) -> str:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "-", character_id).strip("-") or "character"
    return str(root / "assets" / "characters" / safe_id / "reference.png")


def _display_name(character_id: str) -> str:
    return " ".join(part.capitalize() for part in re.split(r"[_-]+", character_id) if part)


def character_catalog_to_config(catalog: CharacterCatalog) -> dict[str, dict[str, dict[str, Any]]]:
    output: dict[str, dict[str, dict[str, Any]]] = {"channel": {}, "episode": {}}
    for profile in catalog.profiles:
        output[profile.scope][profile.character_id] = {
            "name": profile.name,
            "visual_description": profile.visual_description,
            "reference_image": profile.reference_image,
            **({"aliases": list(profile.aliases)} if profile.aliases else {}),
        }
    return {"characters": output}
