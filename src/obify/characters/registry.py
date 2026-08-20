"""Load an episode or channel character registry without provider coupling."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import yaml

from obify.domain import (
    CharacterIdentitySpec,
    CharacterProfile,
    CharacterReference,
    CharacterRegistry,
)
from obify.storage import ChannelRef


class CharacterRegistryError(ValueError):
    """Raised when a character registry cannot be trusted as production input."""


CONTINUITY_LOCKS = {"none", "soft", "high"}
CHARACTER_SCOPES = {"channel", "episode", "generated", "generic"}
CHARACTER_STATUSES = {
    "draft",
    "needs_reference",
    "ready",
    "rejected",
    "stale",
    "approved",
}
CHARACTER_ENTITY_TYPES = {
    "named_identity",
    "recurring_role",
    "anonymous_ensemble",
    "generic_extra",
}
SCOPED_CHARACTER_GROUPS = ("channel", "episode", "generated", "generic")


@dataclass(frozen=True)
class _RegistryEntry:
    character_id: str
    raw: dict[str, Any]
    root: Path
    default_scope: str | None = None


def load_character_registry(
    project_root: Path,
    configured: object = None,
    *,
    channel_root: Path | None = None,
) -> CharacterRegistry:
    """Load `characters.yaml`, or an explicitly supplied merged config mapping."""

    project_root = Path(project_root)
    raw = configured
    if raw is None:
        path = project_root / "characters.yaml"
        if not path.exists():
            return CharacterRegistry()
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            raise CharacterRegistryError(f"could not parse {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise CharacterRegistryError("characters must be a mapping")
    entries = _normalize_character_entries(
        raw.get("characters", raw),
        episode_root=project_root,
        channel_root=channel_root or _channel_root_for_project(project_root),
    )
    if not isinstance(entries, tuple):
        raise CharacterRegistryError("characters must be a mapping of character ids")

    profiles = tuple(
        _profile(entry.root, entry.character_id, entry.raw, default_scope=entry.default_scope)
        for entry in entries
    )
    ids = [profile.character_id for profile in profiles]
    if len(ids) != len(set(ids)):
        raise CharacterRegistryError("character ids must be unique")
    return CharacterRegistry(characters=profiles)


def character_registry_to_config(
    registry: CharacterRegistry,
) -> dict[str, dict[str, dict[str, Any]]]:
    """Serialize a registry back into the scoped config shape accepted by the loader."""

    grouped: dict[str, dict[str, dict[str, Any]]] = {scope: {} for scope in SCOPED_CHARACTER_GROUPS}
    for profile in registry.characters:
        grouped.setdefault(profile.scope, {})[profile.character_id] = _profile_config(profile)
    return {"characters": {scope: entries for scope, entries in grouped.items() if entries}}


def _profile_config(profile: CharacterProfile) -> dict[str, Any]:
    return {
        "scope": profile.scope,
        "lock": profile.lock,
        "status": profile.status,
        "aliases": profile.aliases,
        "reference_images": profile.reference_images,
        "reference_set_id": profile.reference_set_id,
        "description": profile.description,
        "traits": profile.traits,
        "wardrobe": profile.wardrobe,
        "age": profile.age,
        "setting": profile.setting,
        "approved": profile.approved,
        "source": profile.source,
        "version": profile.version,
        "reference_count": profile.reference_count,
        "reference_styles": profile.reference_styles,
        "entity_type": profile.entity_type,
        "identity_spec": asdict(profile.identity_spec) if profile.identity_spec else None,
        "references": tuple(asdict(reference) for reference in profile.references),
        "profile_fingerprint": profile.profile_fingerprint,
    }


def _normalize_character_entries(
    raw: object,
    *,
    episode_root: Path,
    channel_root: Path | None,
    default_scope: str | None = None,
) -> tuple[_RegistryEntry, ...]:
    if isinstance(raw, dict) and default_scope is None and _is_scoped_character_mapping(raw):
        return _normalize_scoped_character_entries(
            raw, episode_root=episode_root, channel_root=channel_root
        )
    if not isinstance(raw, list):
        if not isinstance(raw, dict):
            raise CharacterRegistryError("characters must be a mapping of character ids")
        return tuple(
            _RegistryEntry(
                character_id=str(character_id).strip(),
                raw=dict(value),
                root=_root_for_scope(
                    str(value.get("scope") or default_scope or "episode"),
                    episode_root,
                    channel_root,
                ),
                default_scope=default_scope,
            )
            for character_id, value in raw.items()
            if _validate_mapping_entry(character_id, value)
        )
    if not raw:
        return ()
    entries: list[_RegistryEntry] = []
    seen: set[str] = set()
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise CharacterRegistryError("characters list items must be mappings")
        character_id = item.get("id") or item.get("character_id")
        if not isinstance(character_id, str) or not character_id.strip():
            raise CharacterRegistryError(f"characters list item {index} must include id")
        character_id = character_id.strip()
        if character_id in seen:
            raise CharacterRegistryError(f"character {character_id!r} is defined more than once")
        seen.add(character_id)
        raw_entry = {
            str(key): value for key, value in item.items() if key not in {"id", "character_id"}
        }
        root = _root_for_scope(
            str(raw_entry.get("scope") or default_scope or "episode"), episode_root, channel_root
        )
        entries.append(
            _RegistryEntry(
                character_id=character_id, raw=raw_entry, root=root, default_scope=default_scope
            )
        )
    return tuple(entries)


def _normalize_scoped_character_entries(
    raw: dict,
    *,
    episode_root: Path,
    channel_root: Path | None,
) -> tuple[_RegistryEntry, ...]:
    unknown = sorted(set(raw) - set(SCOPED_CHARACTER_GROUPS))
    if unknown:
        raise CharacterRegistryError(
            "scoped characters cannot mix scope groups with character ids: " + ", ".join(unknown)
        )
    entries: list[_RegistryEntry] = []
    seen: dict[str, str] = {}
    for scope in SCOPED_CHARACTER_GROUPS:
        scoped_raw = raw.get(scope)
        if scoped_raw in (None, {}, []):
            continue
        for entry in _normalize_character_entries(
            scoped_raw,
            episode_root=episode_root,
            channel_root=channel_root,
            default_scope=scope,
        ):
            previous = seen.get(entry.character_id)
            if previous is not None:
                raise CharacterRegistryError(
                    f"character {entry.character_id!r} is defined in multiple scopes: {previous}, {scope}"
                )
            seen[entry.character_id] = scope
            scoped_entry = dict(entry.raw)
            scoped_entry.setdefault("scope", scope)
            entries.append(
                _RegistryEntry(
                    character_id=entry.character_id,
                    raw=scoped_entry,
                    root=_root_for_scope(scope, episode_root, channel_root),
                    default_scope=scope,
                )
            )
    return tuple(entries)


def _is_scoped_character_mapping(raw: dict) -> bool:
    return any(key in raw for key in SCOPED_CHARACTER_GROUPS)


def _validate_mapping_entry(character_id: object, value: object) -> bool:
    if not isinstance(character_id, str) or not character_id.strip():
        raise CharacterRegistryError("character ids must be non-empty strings")
    if not isinstance(value, dict):
        raise CharacterRegistryError(f"character {character_id!r} must be a mapping")
    return True


def _profile(
    project_root: Path,
    character_id: object,
    raw: object,
    *,
    default_scope: str | None = None,
) -> CharacterProfile:
    if not isinstance(character_id, str) or not character_id.strip():
        raise CharacterRegistryError("character ids must be non-empty strings")
    if not isinstance(raw, dict):
        raise CharacterRegistryError(f"character {character_id!r} must be a mapping")
    unknown = sorted(
        set(raw)
        - {
            "scope",
            "lock",
            "status",
            "aliases",
            "reference_images",
            "reference_set_id",
            "description",
            "traits",
            "wardrobe",
            "age",
            "setting",
            "approved",
            "source",
            "version",
            "reference_count",
            "reference_styles",
            "entity_type",
            "identity_spec",
            "references",
            "profile_fingerprint",
        }
    )
    if unknown:
        raise CharacterRegistryError(
            f"character {character_id!r} contains unsupported key(s): {', '.join(unknown)}"
        )
    scope = raw.get("scope", default_scope or "episode")
    if scope not in CHARACTER_SCOPES:
        raise CharacterRegistryError(
            f"character {character_id!r}.scope must be channel, episode, generated, or generic"
        )
    lock = raw.get("lock", "high" if scope == "channel" else "soft")
    if lock not in CONTINUITY_LOCKS:
        raise CharacterRegistryError(f"character {character_id!r}.lock must be none, soft, or high")
    entity_type = raw.get("entity_type")
    if entity_type is None:
        entity_type = "anonymous_ensemble" if scope == "generic" else "named_identity"
    if entity_type not in CHARACTER_ENTITY_TYPES:
        raise CharacterRegistryError(
            f"character {character_id!r}.entity_type must be named_identity, recurring_role, "
            "anonymous_ensemble, or generic_extra"
        )
    aliases = raw.get("aliases", ())
    if isinstance(aliases, str):
        aliases = (aliases,)
    if not isinstance(aliases, (list, tuple)) or not all(
        isinstance(value, str) and value.strip() for value in aliases
    ):
        raise CharacterRegistryError(
            f"character {character_id!r}.aliases must be a list of strings"
        )
    reference_set_id = raw.get("reference_set_id")
    description = raw.get("description")
    if reference_set_id is not None and (
        not isinstance(reference_set_id, str) or not reference_set_id.strip()
    ):
        raise CharacterRegistryError(
            f"character {character_id!r}.reference_set_id must be a non-empty string"
        )
    if description is not None and (not isinstance(description, str) or not description.strip()):
        raise CharacterRegistryError(
            f"character {character_id!r}.description must be a non-empty string"
        )
    traits = raw.get("traits", ())
    if isinstance(traits, str):
        traits = (traits,)
    if not isinstance(traits, (list, tuple)) or not all(
        isinstance(value, str) and value.strip() for value in traits
    ):
        raise CharacterRegistryError(f"character {character_id!r}.traits must be a list of strings")
    wardrobe = raw.get("wardrobe")
    age = raw.get("age")
    setting = raw.get("setting")
    source = raw.get("source", "configured")
    if not isinstance(source, str) or not source.strip():
        raise CharacterRegistryError(
            f"character {character_id!r}.source must be a non-empty string"
        )
    source = source.strip()
    references = raw.get("reference_images", ())
    if not isinstance(references, (list, tuple)) or not all(
        isinstance(value, str) and value.strip() for value in references
    ):
        raise CharacterRegistryError(
            f"character {character_id!r}.reference_images must be a list of paths"
        )
    normalized = tuple(_relative_or_absolute(project_root, value) for value in references)
    existing = tuple(path for path in normalized if Path(path).is_file())
    missing = tuple(path for path in normalized if not Path(path).is_file())
    if missing and source != "generated_reference":
        raise CharacterRegistryError(
            f"character {character_id!r} has missing reference image(s): {', '.join(missing)}"
        )
    normalized = existing if source == "generated_reference" else normalized
    approved = raw.get("approved")
    status = raw.get("status")
    if source == "generated_reference" and missing and status in {"approved", "ready"}:
        status = None
        approved = None
    if status is not None and status not in CHARACTER_STATUSES:
        raise CharacterRegistryError(
            f"character {character_id!r}.status must be draft, needs_reference, ready, or rejected"
        )
    reference_count = raw.get("reference_count", 1)
    if not isinstance(reference_count, int) or reference_count < 1 or reference_count > 6:
        raise CharacterRegistryError(
            f"character {character_id!r}.reference_count must be an integer from 1 to 6"
        )
    version = raw.get("version", 1)
    if not isinstance(version, int) or version < 1:
        raise CharacterRegistryError(f"character {character_id!r}.version must be an integer >= 1")
    reference_styles = raw.get("reference_styles", ())
    if isinstance(reference_styles, str):
        reference_styles = (reference_styles,)
    if not isinstance(reference_styles, (list, tuple)) or not all(
        isinstance(value, str) and value.strip() for value in reference_styles
    ):
        raise CharacterRegistryError(
            f"character {character_id!r}.reference_styles must be a list of strings"
        )
    if wardrobe is not None and (not isinstance(wardrobe, str) or not wardrobe.strip()):
        raise CharacterRegistryError(
            f"character {character_id!r}.wardrobe must be a non-empty string"
        )
    if age is not None and (not isinstance(age, str) or not age.strip()):
        raise CharacterRegistryError(f"character {character_id!r}.age must be a non-empty string")
    if setting is not None and (not isinstance(setting, str) or not setting.strip()):
        raise CharacterRegistryError(
            f"character {character_id!r}.setting must be a non-empty string"
        )
    if approved is not None and not isinstance(approved, bool):
        raise CharacterRegistryError(f"character {character_id!r}.approved must be a boolean")
    approved_value = _approved_value(approved, normalized, status)
    identity_spec = _identity_spec(character_id.strip(), raw.get("identity_spec"))
    typed_references = _typed_references(character_id.strip(), raw.get("references"))
    return CharacterProfile(
        character_id=character_id.strip(),
        scope=scope,
        lock=lock,
        status=_status_value(
            status, lock=lock, approved=approved_value, reference_images=normalized
        ),
        aliases=tuple(value.strip() for value in aliases),
        reference_images=normalized,
        reference_set_id=(
            reference_set_id.strip()
            if isinstance(reference_set_id, str)
            else f"{character_id.strip()}-v{version}"
            if normalized
            else None
        ),
        description=description.strip() if isinstance(description, str) else None,
        traits=tuple(value.strip() for value in traits),
        wardrobe=wardrobe.strip() if isinstance(wardrobe, str) else None,
        age=age.strip() if isinstance(age, str) else None,
        setting=setting.strip() if isinstance(setting, str) else None,
        approved=approved_value,
        source=source,
        version=version,
        reference_count=reference_count,
        reference_styles=tuple(value.strip() for value in reference_styles),
        entity_type=entity_type,
        identity_spec=identity_spec,
        references=typed_references,
        profile_fingerprint=(
            str(raw["profile_fingerprint"]).strip() if raw.get("profile_fingerprint") else None
        ),
    )


def _identity_spec(character_id: str, raw: object) -> CharacterIdentitySpec | None:
    if raw in (None, {}):
        return None
    if not isinstance(raw, dict):
        raise CharacterRegistryError(f"character {character_id!r}.identity_spec must be a mapping")
    allowed = {
        "age_band",
        "presentation",
        "heritage",
        "complexion",
        "face_shape",
        "eyes",
        "brows",
        "nose",
        "hair",
        "build",
        "distinctive_markers",
        "avoid_similarity_to",
    }
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise CharacterRegistryError(
            f"character {character_id!r}.identity_spec contains unsupported key(s): "
            + ", ".join(unknown)
        )
    values = dict(raw)
    for key in ("distinctive_markers", "avoid_similarity_to"):
        value = values.get(key, ())
        if isinstance(value, str):
            value = (value,)
        if not isinstance(value, (list, tuple)):
            raise CharacterRegistryError(
                f"character {character_id!r}.identity_spec.{key} must be a list of strings"
            )
        values[key] = tuple(str(item).strip() for item in value if str(item).strip())
    return CharacterIdentitySpec(**values)


def _typed_references(character_id: str, raw: object) -> tuple[CharacterReference, ...]:
    if raw in (None, (), []):
        return ()
    if not isinstance(raw, (list, tuple)):
        raise CharacterRegistryError(f"character {character_id!r}.references must be a list")
    references: list[CharacterReference] = []
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict):
            raise CharacterRegistryError(
                f"character {character_id!r}.references item {index} must be a mapping"
            )
        references.append(CharacterReference(**item))
    return tuple(references)


def _relative_or_absolute(project_root: Path, value: str) -> str:
    path = Path(value).expanduser()
    return path.as_posix() if path.is_absolute() else (project_root / path).resolve().as_posix()


def _channel_root_for_project(project_root: Path) -> Path | None:
    channel = ChannelRef.from_episode_root(project_root)
    return channel.root if channel is not None else None


def _root_for_scope(scope: str, episode_root: Path, channel_root: Path | None) -> Path:
    if scope == "channel":
        return channel_root or episode_root
    return episode_root


def _approved_value(approved: object, reference_images: tuple[str, ...], status: object) -> bool:
    # Legacy compatibility only. Continuity gates on ready reference files, not approval.
    if approved is not None:
        return bool(approved)
    if status in {"approved", "ready"}:
        return True
    return bool(reference_images)


def _status_value(
    status: object, *, lock: str, approved: bool, reference_images: tuple[str, ...]
) -> str:
    if status == "approved":
        return "ready"
    if isinstance(status, str):
        return status
    if approved:
        return "ready"
    if lock in {"high", "soft"} and not reference_images:
        return "needs_reference"
    return "ready" if reference_images else "draft"
