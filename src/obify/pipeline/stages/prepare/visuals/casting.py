"""Character and cast resolution for visual requests."""

from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

from obify.domain import AssetRequest, Clip

_ENTITY_TYPES = {
    "named_identity",
    "recurring_role",
    "anonymous_ensemble",
    "generic_extra",
}


def _explicit_character_ids(raw: object) -> tuple[str, ...]:
    if isinstance(raw, str):
        raw = (raw,)
    if not isinstance(raw, (list, tuple)):
        return ()
    return tuple(str(value).strip() for value in raw if str(value).strip())

def _configured_character_catalog(settings: dict) -> tuple[dict[str, Any], ...]:
    raw = settings.get("characters")
    if not isinstance(raw, dict):
        return ()
    entries = raw.get("characters", raw)
    catalog: list[dict[str, Any]] = []
    scoped_groups = ("channel", "episode", "generated", "generic")
    if isinstance(entries, dict) and any(key in entries for key in scoped_groups):
        for scope in scoped_groups:
            scoped = entries.get(scope)
            if isinstance(scoped, dict):
                for character_id, value in scoped.items():
                    item = value if isinstance(value, dict) else {}
                    normalized = _character_catalog_item(character_id, item, default_scope=scope)
                    if normalized is not None:
                        catalog.append(normalized)
            elif isinstance(scoped, list):
                for item in scoped:
                    if not isinstance(item, dict):
                        continue
                    character_id = item.get("id") or item.get("character_id")
                    normalized = _character_catalog_item(character_id, item, default_scope=scope)
                    if normalized is not None:
                        catalog.append(normalized)
    elif isinstance(entries, dict):
        for character_id, value in entries.items():
            item = value if isinstance(value, dict) else {}
            normalized = _character_catalog_item(character_id, item, default_scope="episode")
            if normalized is not None:
                catalog.append(normalized)
    elif isinstance(entries, list):
        for item in entries:
            if not isinstance(item, dict):
                continue
            character_id = item.get("id") or item.get("character_id")
            normalized = _character_catalog_item(character_id, item, default_scope="episode")
            if normalized is not None:
                catalog.append(normalized)
    return tuple(
        dict(item) for item in {entry["character_id"]: entry for entry in catalog}.values()
    )


def _character_catalog_item(
    character_id: object,
    raw: dict[str, Any],
    *,
    default_scope: str,
) -> dict[str, Any] | None:
    normalized_id = _string_or_none(character_id)
    if normalized_id is None:
        return None
    aliases = _string_tuple(raw.get("aliases") or raw.get("alias"))
    traits = _string_tuple(raw.get("traits"))
    item: dict[str, Any] = {
        "character_id": normalized_id,
        "scope": _string_or_none(raw.get("scope")) or default_scope,
        "entity_type": _normalized_entity_type(raw.get("entity_type")),
        "description": _string_or_none(raw.get("description")),
        "aliases": aliases,
        "traits": traits,
        "wardrobe": _string_or_none(raw.get("wardrobe")),
        "age": raw.get("age"),
        "setting": _string_or_none(raw.get("setting")),
    }
    return {key: value for key, value in item.items() if value not in (None, (), "")}


def _configured_character_ids(settings: dict) -> tuple[str, ...]:
    return tuple(item["character_id"] for item in _configured_character_catalog(settings))


def _candidate_character_ids(clip: Clip) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            (
                *_explicit_character_ids(clip.metadata.get("candidate_character_ids")),
                *_explicit_character_ids(clip.character_ids),
                *_explicit_character_ids(clip.metadata.get("character_ids")),
            )
        )
    )


def _allowed_character_ids(settings: dict, clip: Clip) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys((*_configured_character_ids(settings), *_candidate_character_ids(clip)))
    )


def _resolve_visible_character_ids(
    *,
    agent_intent: dict[str, Any] | None,
    explicit: object,
    candidates: tuple[str, ...],
    character_catalog: tuple[dict[str, Any], ...],
    texts: tuple[object, ...],
) -> tuple[str, ...]:
    if agent_intent is not None:
        agent_cast = _cast_members(agent_intent.get("cast"), character_catalog=character_catalog)
        if agent_cast:
            return tuple(item["entity_id"] for item in agent_cast)
    if agent_intent is not None and "visible_character_ids" in agent_intent:
        return _canonical_character_ids(agent_intent.get("visible_character_ids"), character_catalog)
    if explicit is not None:
        return _canonical_character_ids(explicit, character_catalog)

    catalog_by_id = {item["character_id"]: item for item in character_catalog}
    visible: list[str] = []
    fallback_candidates = tuple(
        dict.fromkeys(
            (
                *candidates,
                *(
                    item["character_id"]
                    for item in character_catalog
                    if item.get("scope") != "channel"
                ),
            )
        )
    )
    for character_id in fallback_candidates:
        profile = catalog_by_id.get(character_id)
        if profile is not None and profile.get("scope") == "channel":
            continue
        aliases = _string_tuple(profile.get("aliases")) if profile is not None else ()
        if any(_text_mentions_character(text, character_id, aliases) for text in texts):
            visible.append(character_id)
    return tuple(dict.fromkeys(_canonical_character_id(character_id, character_catalog) for character_id in visible))


def _resolve_cast(
    *,
    agent_intent: dict[str, Any] | None,
    explicit: object,
    character_ids: tuple[str, ...],
    character_catalog: tuple[dict[str, Any], ...] = (),
) -> tuple[dict[str, Any], ...]:
    if agent_intent is not None:
        cast = _cast_members(agent_intent.get("cast"), character_catalog=character_catalog)
        if cast:
            return cast
    cast = _cast_members(explicit, character_catalog=character_catalog)
    if cast:
        return cast
    catalog_by_id = {item["character_id"]: item for item in character_catalog}
    return tuple(
        _profile_cast_context(
            {
                "entity_id": character_id,
                "entity_type": _catalog_entity_type(character_id, catalog_by_id),
            },
            catalog_by_id.get(character_id),
        )
        for character_id in character_ids
    )


def relink_request_characters(
    request: AssetRequest,
    character_catalog: tuple[dict[str, Any], ...],
) -> AssetRequest:
    """Apply catalog aliases to an existing visual decision without re-directing it."""
    character_ids = _canonical_character_ids(request.character_ids, character_catalog)
    cast = _resolve_cast(
        agent_intent=None,
        explicit=request.metadata.get("cast"),
        character_ids=character_ids,
        character_catalog=character_catalog,
    )
    if cast:
        character_ids = tuple(dict.fromkeys(item["entity_id"] for item in cast))
    return replace(
        request,
        character_ids=character_ids,
        reference_images=(),
        references=(),
        depends_on_request_ids=(),
        metadata={**request.metadata, "cast": cast},
    )


def _cast_members(
    raw: object,
    *,
    character_catalog: tuple[dict[str, Any], ...] = (),
) -> tuple[dict[str, Any], ...]:
    if not isinstance(raw, (list, tuple)):
        return ()
    members: list[dict[str, Any]] = []
    for value in raw:
        if not isinstance(value, dict):
            continue
        entity_id = _string_or_none(value.get("entity_id") or value.get("character_id"))
        if entity_id is None:
            continue
        entity_id = _allowed_character_id(entity_id, character_catalog)
        if entity_id is None:
            continue
        entity_type = _normalized_entity_type(value.get("entity_type"))
        if not _is_configured_character(entity_id, character_catalog):
            entity_type = _default_entity_type(entity_id)
        elif entity_type is None:
            entity_type = _default_entity_type(entity_id)
        member = {"entity_id": entity_id, "entity_type": entity_type}
        profile = next(
            (item for item in character_catalog if item["character_id"] == entity_id), None
        )
        description = _string_or_none(value.get("visual_description") or value.get("description"))
        if description is None and profile is not None:
            description = _string_or_none(profile.get("description"))
        if description:
            member["visual_description"] = description
        name = _string_or_none(value.get("name"))
        if name is None and profile is not None:
            name = _string_or_none(profile.get("name"))
        if name:
            member["name"] = name
        for key in ("look_id", "moment_id"):
            text = _string_or_none(value.get(key))
            if text:
                member[key] = text
        for key in ("state_tags", "held_props"):
            raw_items = value.get(key)
            if isinstance(raw_items, (list, tuple)):
                items = tuple(str(item).strip() for item in raw_items if str(item).strip())
                if items:
                    member[key] = items
        wardrobe = _string_or_none(value.get("wardrobe"))
        if wardrobe:
            member["wardrobe"] = wardrobe
        else:
            if profile and _string_or_none(profile.get("wardrobe")):
                member["wardrobe"] = _string_or_none(profile.get("wardrobe"))
        members.append(_profile_cast_context(member, profile))
    return tuple({member["entity_id"]: member for member in members}.values())


def _profile_cast_context(
    member: dict[str, Any], profile: dict[str, Any] | None
) -> dict[str, Any]:
    """Keep conservative profile provenance available to the visual-director prompt."""
    if profile is None:
        return member
    for key in ("source_ids", "claim_ids", "depiction_policy"):
        value = profile.get(key)
        if value not in (None, (), ""):
            member[key] = value
    # Aliases are source-linked identity context for discovered profiles. Existing
    # configured casts keep their previous compact request shape.
    if profile.get("depiction_policy") == "conservative_illustrated":
        aliases = profile.get("aliases")
        if aliases not in (None, (), ""):
            member["aliases"] = aliases
    description = _string_or_none(profile.get("description"))
    if description and "visual_description" not in member:
        member["visual_description"] = description
    name = _string_or_none(profile.get("name"))
    if name and "name" not in member:
        member["name"] = name
    return member


def _canonical_character_ids(
    raw: object,
    character_catalog: tuple[dict[str, Any], ...],
) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            resolved
            for character_id in _explicit_character_ids(raw)
            if (resolved := _allowed_character_id(character_id, character_catalog)) is not None
        )
    )


def _canonical_character_id(
    character_id: str,
    character_catalog: tuple[dict[str, Any], ...],
) -> str:
    """Resolve configured aliases before a visual request can create a new identity."""
    target = _character_key(character_id)
    for profile in character_catalog:
        canonical = profile["character_id"]
        names = (canonical, *_string_tuple(profile.get("aliases")))
        if any(_character_key(name) == target for name in names):
            return canonical
    return character_id


def _allowed_character_id(
    character_id: str,
    character_catalog: tuple[dict[str, Any], ...],
) -> str | None:
    """Keep named identities catalog-backed while allowing explicitly generic roles."""
    canonical = _canonical_character_id(character_id, character_catalog)
    if _is_configured_character(canonical, character_catalog):
        return canonical
    return canonical if _default_entity_type(canonical) != "named_identity" else None


def _is_configured_character(
    character_id: str, character_catalog: tuple[dict[str, Any], ...]
) -> bool:
    return any(profile["character_id"] == character_id for profile in character_catalog)


def _character_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def _default_entity_type(character_id: str) -> str:
    normalized = re.sub(r"[^a-z]+", " ", character_id.lower()).strip()
    tokens = normalized.split()
    if not tokens:
        return "named_identity"
    if tokens[0] in {"generic", "extra", "background", "unknown", "unnamed"}:
        return "generic_extra"
    collective_tokens = {
        "group",
        "crowd",
        "audience",
        "villagers",
        "workers",
        "soldiers",
        "people",
        "family",
        "tribe",
        "community",
        "communities",
        "observers",
        "watchers",
        "onlookers",
        "bystanders",
        "foragers",
    }
    if any(token in collective_tokens for token in tokens):
        return "anonymous_ensemble"
    if tokens[0] in {"anon", "anonymous"}:
        return "generic_extra"
    if _is_dynamic_visual_entity_id(character_id):
        return "generic_extra"
    return "named_identity"


def _normalized_entity_type(value: object) -> str | None:
    entity_type = _string_or_none(value)
    return entity_type if entity_type in _ENTITY_TYPES else None

def _catalog_entity_type(
    character_id: str,
    catalog_by_id: dict[str, dict[str, Any]],
) -> str:
    configured = _normalized_entity_type(catalog_by_id.get(character_id, {}).get('entity_type'))
    return configured or _default_entity_type(character_id)


def _is_dynamic_visual_entity_id(character_id: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]+", " ", character_id.lower()).strip()
    tokens = normalized.split()
    if not tokens:
        return False
    if tokens[0] in {"anon", "anonymous", "generic", "extra", "background", "unknown", "unnamed"}:
        return True
    dynamic_role_tokens = {
        "watcher",
        "watchers",
        "onlooker",
        "onlookers",
        "bystander",
        "bystanders",
        "forager",
        "foragers",
        "observer",
        "observers",
        "processor",
        "processors",
        "worker",
        "workers",
        "villager",
        "villagers",
        "adult",
        "child",
        "elder",
        "person",
        "individual",
        "institutional",
        "decision",
        "maker",
        "official",
        "crowd",
        "group",
    }
    if (
        any(token in dynamic_role_tokens for token in tokens)
        and re.search(r"(?:^|[_-])\d{2,}$", character_id) is not None
    ):
        return True
    contextual_tokens = {
        "ancient",
        "prehistoric",
        "community",
        "trusted",
        "camp",
        "sick",
        "first",
    }
    return bool(set(tokens) & dynamic_role_tokens) and bool(set(tokens) & contextual_tokens)


def _text_mentions_character(text: object, character_id: str, aliases: tuple[str, ...]) -> bool:
    haystack = re.sub(r"[_-]+", " ", str(text or "").lower())
    for name in (character_id, *aliases):
        token = re.sub(r"[_-]+", " ", name.lower()).strip()
        if token and re.search(rf"(?<!\w){re.escape(token)}(?!\w)", haystack):
            return True
    return False

def _string_or_none(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _string_tuple(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()




