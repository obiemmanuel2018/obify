from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import re
from typing import Any

from obify.agents import AgentInput, AgentRegistry, validated_intent
from obify.characters import character_registry_to_config, load_character_registry
from obify.domain import (
    AssetPlan,
    AssetRequest,
    CharacterAppearance,
    CharacterIdentitySpec,
    CharacterLook,
    CharacterPlan,
    CharacterProfile,
    CharacterRegistry,
    EnsembleProfile,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.creative_brief import creative_brief_for_role
from obify.pipeline.state import PipelineState


@dataclass(frozen=True)
class CharacterPlanningStage:
    """Build the canonical cast and appearance map before reference generation."""

    name: str = "character_planning"
    agents: AgentRegistry | None = None

    def cache_fingerprint(self, context: PipelineContext, state: PipelineState) -> None:
        """Use physical character-plan presence as the cache key."""
        del context, state
        return None

    def materialize_cached_outputs(
        self, context: PipelineContext, state: PipelineState
    ) -> PipelineState:
        """Restore request bindings and runtime character settings from a persisted plan."""
        if state.character_plan is None:
            return state
        plan = state.character_plan
        registry = CharacterRegistry(characters=plan.characters)
        _store_registry_in_settings(context, registry)
        updated = _bind_appearances_to_asset_requests(state, plan.appearances)
        if "character_registry" not in updated.artifacts:
            updated = updated.with_artifact(
                "character_registry",
                {
                    "characters": plan.characters,
                    "metadata": {
                        "source": "physical_character_plan",
                        "character_count": len(plan.characters),
                    },
                },
            )
        if "character_appearances" not in updated.artifacts:
            updated = updated.with_artifact(
                "character_appearances",
                {
                    "appearances": plan.appearances,
                    "metadata": {
                        "source": "physical_character_plan",
                        "appearance_count": len(plan.appearances),
                    },
                },
            )
        return updated

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        configured = load_character_registry(
            context.project.root,
            context.settings.get("characters"),
        )
        registry = _planned_registry(state, configured)
        registry = _complete_identity_specs(registry)
        registry = _character_directed_registry(
            context, state, registry, configured=configured, agents=self.agents
        )
        _validate_identity_registry(registry)
        appearances = _character_appearances(state)
        state = _bind_appearances_to_asset_requests(state, appearances)
        character_plan = CharacterPlan(
            characters=registry.characters,
            looks=_character_looks(registry, appearances),
            ensembles=_ensemble_profiles(registry),
            appearances=appearances,
            metadata={
                "character_count": len(registry.characters),
                "ensemble_count": sum(
                    profile.entity_type == "anonymous_ensemble" for profile in registry.characters
                ),
            },
        )
        _store_registry_in_settings(context, registry)
        payload = {
            "characters": registry.characters,
            "metadata": _registry_metadata(registry, configured),
        }
        appearances_payload = {
            "appearances": appearances,
            "metadata": {
                "appearance_count": len(appearances),
                "character_ids": tuple(dict.fromkeys(item.character_id for item in appearances)),
                "clip_counts": _character_clip_counts(appearances),
            },
        }
        context.ensure_structure()
        context.manifests.write_json(
            context.cache.plan_artifact("character-registry"),
            payload,
        )
        context.manifests.write_json(
            context.cache.plan_artifact("character-appearances"),
            appearances_payload,
        )
        return (
            state.with_character_plan(character_plan)
            .with_artifact("character_registry", payload)
            .with_artifact("character_appearances", appearances_payload)
        )


def _character_clip_counts(
    appearances: tuple[CharacterAppearance, ...],
) -> dict[str, int]:
    counts: dict[str, set[str]] = {}
    for appearance in appearances:
        identity = (
            appearance.clip_id
            or appearance.request_id
            or appearance.scene_id
            or f"appearance-{len(counts.get(appearance.character_id, set()))}"
        )
        counts.setdefault(appearance.character_id, set()).add(identity)
    return {character_id: len(clip_ids) for character_id, clip_ids in counts.items()}


def _bind_appearances_to_asset_requests(
    state: PipelineState,
    appearances: tuple[CharacterAppearance, ...],
) -> PipelineState:
    if state.assets is None or not appearances:
        return state
    requests = tuple(
        _bind_appearances_to_request(request, appearances) for request in state.assets.requests
    )
    return state.with_assets(
        AssetPlan(
            requests=requests,
            assets=state.assets.assets,
            metadata=state.assets.metadata,
        )
    )


def _bind_appearances_to_request(
    request: AssetRequest,
    appearances: tuple[CharacterAppearance, ...],
) -> AssetRequest:
    if request.kind not in {"image", "video"}:
        return request
    matched = _appearances_for_request(request, appearances)
    if not matched:
        return request
    character_ids = tuple(dict.fromkeys(item.character_id for item in matched))
    prominence = {item.character_id: item.prominence for item in matched}
    face_visibility = {item.character_id: item.face_visibility for item in matched}
    continuity_modes = {item.character_id: item.continuity_mode for item in matched}
    sources = tuple(
        dict.fromkeys(str(item.metadata.get("source") or "appearance") for item in matched)
    )
    return replace(
        request,
        metadata={
            **request.metadata,
            "visible_character_ids": character_ids,
            "character_ids": character_ids,
            "visible_characters": character_ids,
            "character_prominence": prominence,
            "character_face_visibility": face_visibility,
            "character_continuity_modes": continuity_modes,
            "cast": tuple(_appearance_cast_payload(item) for item in matched),
            "character_appearance_sources": sources,
        },
    )


def _appearances_for_request(
    request: AssetRequest,
    appearances: tuple[CharacterAppearance, ...],
) -> tuple[CharacterAppearance, ...]:
    by_request = tuple(item for item in appearances if item.request_id == request.request_id)
    if by_request:
        return by_request

    clip_id = _string_or_none(request.metadata.get("clip_id"))
    by_clip = tuple(
        item
        for item in appearances
        if clip_id is not None and item.clip_id == clip_id and item.request_id is None
    )
    if by_clip:
        return by_clip

    by_scene = tuple(
        item
        for item in appearances
        if request.scene_id is not None
        and item.scene_id == request.scene_id
        and item.clip_id is None
        and item.request_id is None
    )
    return by_scene


def _planned_registry(
    state: PipelineState,
    configured: CharacterRegistry,
) -> CharacterRegistry:
    """Promote configured and clearly recurring detected people to canonical cast."""

    configured_ids = {profile.character_id for profile in configured.characters}
    detected = tuple(
        _detected_profile(character_id, data)
        for character_id, data in sorted(_character_occurrences(state).items())
        if character_id not in configured_ids and _is_canonical_detection(character_id, data)
    )
    return CharacterRegistry(characters=(*configured.characters, *detected))


def _is_canonical_detection(character_id: str, data: dict[str, Any]) -> bool:
    entity_type = str(data.get("entity_type") or _default_entity_type(character_id))
    if entity_type == "anonymous_ensemble":
        return True
    if entity_type == "generic_extra":
        return False
    continuity_mode = data.get("continuity_mode")
    if continuity_mode == "off":
        return False
    if continuity_mode == "required":
        return True
    if data.get("identity_spec"):
        return True
    count = int(data.get("count") or 0)
    scene_count = len(data.get("scene_ids") or ())
    sources = data.get("sources") or set()
    return count > 1 or scene_count > 1 or len(sources) > 1


def _character_occurrences(state: PipelineState) -> dict[str, dict[str, Any]]:
    occurrences: dict[str, dict[str, Any]] = {}
    visual_requests = _visual_requests(state)
    if visual_requests:
        for request in visual_requests:
            for character_id in _metadata_character_ids(request.metadata):
                cast_member = _cast_member(request.metadata, character_id)
                _record_character(
                    occurrences,
                    character_id,
                    source="asset_request",
                    scene_id=request.scene_id,
                    description=request.prompt,
                    metadata=request.metadata,
                )
                occurrences[character_id]["entity_type"] = cast_member.get(
                    "entity_type", _default_entity_type(character_id)
                )
                occurrences[character_id]["continuity_mode"] = cast_member.get(
                    "continuity_mode", "preferred"
                )
        _enrich_final_cast_occurrences(state, occurrences)
        return occurrences

    if state.script is not None:
        for segment in state.script.segments:
            ids = _metadata_character_ids(segment.metadata)
            for character_id in ids:
                _record_character(
                    occurrences,
                    character_id,
                    source="script",
                    scene_id=segment.scene_id,
                    description=(
                        segment.metadata.get("character_description")
                        or segment.metadata.get("visual_anchor")
                    ),
                    metadata=segment.metadata,
                )
    if state.clips is not None:
        for clip in state.clips.clips:
            for character_id in clip.character_ids:
                _record_character(
                    occurrences,
                    character_id,
                    source="clip",
                    scene_id=clip.scene_id,
                    description=clip.visual_brief,
                    metadata=clip.metadata,
                )
    if state.assets is not None:
        for request in state.assets.requests:
            for character_id in _metadata_character_ids(request.metadata):
                _record_character(
                    occurrences,
                    character_id,
                    source="asset_request",
                    scene_id=request.scene_id,
                    description=request.prompt,
                    metadata=request.metadata,
                )
    return occurrences


def _record_character(
    occurrences: dict[str, dict[str, Any]],
    character_id: str,
    *,
    source: str,
    scene_id: str | None,
    description: object,
    metadata: dict[str, Any],
) -> None:
    entry = occurrences.setdefault(
        character_id,
        {
            "count": 0,
            "sources": set(),
            "scene_ids": set(),
            "descriptions": [],
            "traits": set(),
            "wardrobe": None,
            "age": None,
            "setting": None,
            "entity_type": _default_entity_type(character_id),
            "identity_spec": None,
            "continuity_mode": None,
        },
    )
    entry["count"] += 1
    entry["sources"].add(source)
    if scene_id:
        entry["scene_ids"].add(scene_id)
    if description:
        entry["descriptions"].append(str(description))
    for key in ("traits", "character_traits"):
        traits = metadata.get(key)
        if isinstance(traits, dict):
            traits = traits.get(character_id)
        if isinstance(traits, str):
            entry["traits"].add(traits)
        elif isinstance(traits, (list, tuple)):
            entry["traits"].update(str(value) for value in traits if str(value).strip())
    for key in ("wardrobe", "age", "setting"):
        raw_value = metadata.get(key)
        if isinstance(raw_value, dict):
            raw_value = raw_value.get(character_id)
        if entry[key] is None and raw_value:
            entry[key] = str(raw_value)
    identity_specs = metadata.get("character_identity_specs")
    if isinstance(identity_specs, dict) and isinstance(identity_specs.get(character_id), dict):
        entry["identity_spec"] = identity_specs[character_id]


def _enrich_final_cast_occurrences(
    state: PipelineState, occurrences: dict[str, dict[str, Any]]
) -> None:
    if not occurrences:
        return
    if state.script is not None:
        for segment in state.script.segments:
            for character_id in _metadata_character_ids(segment.metadata):
                if character_id in occurrences:
                    _record_character(
                        occurrences,
                        character_id,
                        source="script",
                        scene_id=segment.scene_id,
                        description=(
                            segment.metadata.get("character_description")
                            or segment.metadata.get("visual_anchor")
                        ),
                        metadata=segment.metadata,
                    )
    if state.clips is not None:
        for clip in state.clips.clips:
            candidate_ids = _character_ids_from_value(clip.metadata.get("candidate_character_ids"))
            for character_id in (*candidate_ids, *clip.character_ids):
                if character_id in occurrences:
                    _record_character(
                        occurrences,
                        character_id,
                        source="clip",
                        scene_id=clip.scene_id,
                        description=clip.visual_brief,
                        metadata=clip.metadata,
                    )


def _enrich_character(entry: dict[str, Any], description: object, metadata: dict[str, Any]) -> None:
    if description:
        entry["descriptions"].append(str(description))
    for key in ("traits", "character_traits"):
        entry["traits"].update(_character_ids_from_value(metadata.get(key)))
    for key in ("wardrobe", "age", "setting"):
        if entry[key] is None and metadata.get(key):
            entry[key] = str(metadata[key])


def _detected_profile(character_id: str, data: dict[str, Any]) -> CharacterProfile:
    count = int(data["count"])
    scene_count = len(data["scene_ids"])

    entity_type = str(data.get("entity_type") or _default_entity_type(character_id))
    is_ensemble = entity_type in {"anonymous_ensemble", "generic_extra"}
    continuity_mode = data.get("continuity_mode")
    lock = (
        "none"
        if is_ensemble
        else "high"
        if continuity_mode == "required"
        else "none"
        if continuity_mode == "off"
        else "soft"
        if count > 1 or scene_count > 1
        else "none"
    )
    scope = "generic" if is_ensemble or lock == "none" else "generated"
    identity_spec = _identity_spec(character_id, data)
    description = _identity_description(character_id, identity_spec, entity_type)
    return CharacterProfile(
        character_id=character_id,
        scope=scope,  # type: ignore[arg-type]
        lock=lock,  # type: ignore[arg-type]
        status="needs_reference" if lock != "none" else "draft",
        description=description,
        traits=tuple(sorted(data["traits"])),
        wardrobe=data["wardrobe"],
        age=data["age"],
        setting=data["setting"],
        approved=False,
        source="detected",
        reference_count=3 if count > 1 or scene_count > 1 else 2,
        reference_styles=(
            "single clean face identity reference portrait",
            "single clean three-quarter identity reference portrait",
            *(
                ("single clean full-body wardrobe and silhouette reference",)
                if count > 1 or scene_count > 1
                else ()
            ),
        ),
        entity_type=entity_type,  # type: ignore[arg-type]
        identity_spec=identity_spec,
        profile_fingerprint=_profile_fingerprint(character_id, entity_type, identity_spec),
    )


def _character_appearances(state: PipelineState) -> tuple[CharacterAppearance, ...]:
    appearances: list[CharacterAppearance] = []
    visual_requests = _visual_requests(state)
    if visual_requests:
        for request in visual_requests:
            for character_id in _metadata_character_ids(request.metadata):
                cast_member = _cast_member(request.metadata, character_id)
                appearances.append(
                    CharacterAppearance(
                        character_id=character_id,
                        scene_id=request.scene_id,
                        clip_id=_string_or_none(request.metadata.get("clip_id")),
                        request_id=request.request_id,
                        prominence=str(cast_member.get("prominence") or "primary"),  # type: ignore[arg-type]
                        face_visibility=str(
                            cast_member.get("face_visibility") or _face_visibility(request.metadata)
                        ),  # type: ignore[arg-type]
                        continuity_required=cast_member.get("continuity_mode") == "required",
                        entity_type=str(
                            cast_member.get("entity_type") or _default_entity_type(character_id)
                        ),  # type: ignore[arg-type]
                        continuity_mode=str(cast_member.get("continuity_mode") or "preferred"),  # type: ignore[arg-type]
                        look_id=_string_or_none(cast_member.get("look_id")),
                        moment_id=_string_or_none(cast_member.get("moment_id")),
                        state_tags=_string_tuple(cast_member.get("state_tags")),
                        held_props=_string_tuple(cast_member.get("held_props")),
                        metadata={"source": "asset_request", "kind": request.kind},
                    )
                )
        return tuple(appearances)

    if state.script is not None:
        for segment in state.script.segments:
            for character_id in _metadata_character_ids(segment.metadata):
                appearances.append(
                    CharacterAppearance(
                        character_id=character_id,
                        scene_id=segment.scene_id,
                        prominence="primary",
                        face_visibility=_face_visibility(segment.metadata),
                        metadata={"source": "script", "segment_id": segment.segment_id},
                    )
                )
    if state.clips is not None:
        for clip in state.clips.clips:
            for character_id in clip.character_ids:
                appearances.append(
                    CharacterAppearance(
                        character_id=character_id,
                        scene_id=clip.scene_id,
                        clip_id=clip.clip_id,
                        prominence="primary",
                        face_visibility=_face_visibility(clip.metadata),
                        metadata={"source": "clip"},
                    )
                )
    if state.assets is not None:
        for request in state.assets.requests:
            for character_id in _metadata_character_ids(request.metadata):
                appearances.append(
                    CharacterAppearance(
                        character_id=character_id,
                        scene_id=request.scene_id,
                        clip_id=_string_or_none(request.metadata.get("clip_id")),
                        request_id=request.request_id,
                        prominence="primary",
                        face_visibility=_face_visibility(request.metadata),
                        metadata={"source": "asset_request", "kind": request.kind},
                    )
                )
    return tuple(appearances)


def _visual_requests(state: PipelineState) -> tuple[AssetRequest, ...]:
    if state.assets is None:
        return ()
    return tuple(
        request
        for request in state.assets.requests
        if request.kind in {"image", "video"} and request.metadata.get("stage") == "visual"
    )


def _metadata_character_ids(metadata: dict[str, Any]) -> tuple[str, ...]:
    raw = (
        metadata.get("visible_character_ids")
        if "visible_character_ids" in metadata
        else metadata.get("character_ids") or metadata.get("visible_characters") or ()
    )
    return _character_ids_from_value(raw)


def _character_ids_from_value(raw: object) -> tuple[str, ...]:
    if isinstance(raw, str):
        raw = (raw,)
    if not isinstance(raw, (list, tuple)):
        return ()
    return tuple(
        dict.fromkeys(
            character_id
            for value in raw
            if (character_id := _normalize_character_id(value)) is not None
        )
    )


def _normalize_character_id(value: object) -> str | None:
    character_id = str(value).strip()
    if not character_id:
        return None
    if character_id in {"channel", "episode", "generated", "generic"}:
        return None
    return character_id


def _face_visibility(metadata: dict[str, Any]) -> str:
    value = metadata.get("face_visibility") or metadata.get("viewer_face_visibility")
    if isinstance(value, str) and value in {"clear", "partial", "hidden", "none", "unknown"}:
        return value
    return "unknown"


def _string_or_none(value: object) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _string_tuple(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        return (value.strip(),) if value.strip() else ()
    if isinstance(value, (list, tuple)):
        return tuple(str(item).strip() for item in value if str(item).strip())
    return ()


def _cast_member(metadata: dict[str, Any], character_id: str) -> dict[str, Any]:
    raw = metadata.get("cast")
    if isinstance(raw, (list, tuple)):
        for item in raw:
            if not isinstance(item, dict):
                continue
            entity_id = item.get("entity_id") or item.get("character_id")
            if str(entity_id or "").strip() == character_id:
                return item
    return {
        "entity_id": character_id,
        "entity_type": _default_entity_type(character_id),
        "prominence": "primary",
        "face_visibility": _face_visibility(metadata),
        "continuity_mode": (
            "off" if _default_entity_type(character_id) == "anonymous_ensemble" else "preferred"
        ),
    }


def _default_entity_type(character_id: str) -> str:
    words = set(re.sub(r"[^a-z]+", " ", character_id.lower()).split())
    collective = {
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
    }
    return "anonymous_ensemble" if words & collective else "named_identity"


def _identity_spec(character_id: str, data: dict[str, Any]) -> CharacterIdentitySpec | None:
    if data.get("entity_type") in {"anonymous_ensemble", "generic_extra"}:
        return None
    raw = data.get("identity_spec")
    if isinstance(raw, dict):
        return CharacterIdentitySpec(
            age_band=_string_or_none(raw.get("age_band") or data.get("age")),
            presentation=_string_or_none(raw.get("presentation")),
            heritage=_string_or_none(raw.get("heritage")),
            complexion=_string_or_none(raw.get("complexion")),
            face_shape=_string_or_none(raw.get("face_shape")),
            eyes=_string_or_none(raw.get("eyes")),
            brows=_string_or_none(raw.get("brows")),
            nose=_string_or_none(raw.get("nose")),
            hair=_string_or_none(raw.get("hair")),
            build=_string_or_none(raw.get("build")),
            distinctive_markers=_string_tuple(raw.get("distinctive_markers")),
            avoid_similarity_to=_string_tuple(raw.get("avoid_similarity_to")),
        )
    digest = hashlib.sha256(character_id.encode("utf-8")).digest()
    role = character_id.lower()
    age_band = (
        "child"
        if any(token in role for token in ("child", "boy", "girl"))
        else "older adult"
        if any(token in role for token in ("elder", "old", "grand"))
        else _string_or_none(data.get("age")) or "adult"
    )
    face_shapes = ("long angular face", "broad square face", "oval face", "round face")
    noses = (
        "narrow straight nose",
        "broad low bridge",
        "slightly crooked nose",
        "short rounded nose",
    )
    hair = (
        "coarse dark hair",
        "wavy dark hair",
        "close-cropped textured hair",
        "thick tied-back hair",
    )
    markers = (
        "small scar through the left eyebrow",
        "subtle cheek dimple",
        "high asymmetric hairline",
        "faint mark beside the right eye",
    )
    if age_band == "older adult":
        hair_value = "coarse grey-streaked hair"
        marker = "deep age lines around the eyes"
    elif age_band == "child":
        hair_value = "soft cropped dark hair"
        marker = "round youthful cheeks"
    else:
        hair_value = hair[digest[2] % len(hair)]
        marker = markers[digest[3] % len(markers)]
    return CharacterIdentitySpec(
        age_band=age_band,
        face_shape=face_shapes[digest[0] % len(face_shapes)],
        nose=noses[digest[1] % len(noses)],
        hair=hair_value,
        build=("lean build", "sturdy build", "slender build")[digest[4] % 3],
        distinctive_markers=(marker,),
    )


def _identity_description(
    character_id: str, spec: CharacterIdentitySpec | None, entity_type: str
) -> str:
    if entity_type == "anonymous_ensemble":
        return f"Anonymous ensemble {character_id}; varied people, never one repeated identity."
    if spec is None:
        return f"One-off background person {character_id}."
    details = tuple(
        value
        for value in (
            spec.age_band,
            spec.presentation,
            spec.complexion,
            spec.face_shape,
            spec.eyes,
            spec.brows,
            spec.nose,
            spec.hair,
            spec.build,
            *spec.distinctive_markers,
        )
        if value
    )
    return f"Canonical identity for {character_id}: " + ", ".join(details) + "."


def _profile_fingerprint(
    character_id: str, entity_type: str, spec: CharacterIdentitySpec | None
) -> str:
    payload = "|".join(
        (
            "character-profile-v2",
            character_id,
            entity_type,
            repr(spec),
        )
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _appearance_cast_payload(item: CharacterAppearance) -> dict[str, object]:
    return {
        "entity_id": item.character_id,
        "entity_type": item.entity_type,
        "prominence": item.prominence,
        "face_visibility": item.face_visibility,
        "continuity_mode": item.continuity_mode,
        "look_id": item.look_id,
        "moment_id": item.moment_id,
        "state_tags": item.state_tags,
        "held_props": item.held_props,
    }


def _character_looks(
    registry: CharacterRegistry, appearances: tuple[CharacterAppearance, ...]
) -> tuple[CharacterLook, ...]:
    profiles = {profile.character_id: profile for profile in registry.characters}
    looks: dict[str, CharacterLook] = {}
    for appearance in appearances:
        if not appearance.look_id:
            continue
        profile = profiles.get(appearance.character_id)
        looks.setdefault(
            appearance.look_id,
            CharacterLook(
                look_id=appearance.look_id,
                character_id=appearance.character_id,
                wardrobe=profile.wardrobe if profile else None,
                physical_state=appearance.state_tags,
                moment_id=appearance.moment_id,
            ),
        )
    return tuple(looks.values())


def _ensemble_profiles(registry: CharacterRegistry) -> tuple[EnsembleProfile, ...]:
    return tuple(
        EnsembleProfile(
            ensemble_id=profile.character_id,
            wardrobe_range=profile.wardrobe,
            era=profile.setting,
        )
        for profile in registry.characters
        if profile.entity_type == "anonymous_ensemble"
    )


def _registry_metadata(
    registry: CharacterRegistry, configured: CharacterRegistry
) -> dict[str, object]:
    configured_ids = {profile.character_id for profile in configured.characters}
    detected = tuple(
        profile.character_id
        for profile in registry.characters
        if profile.character_id not in configured_ids
    )
    return {
        "registry_character_count": len(registry.characters),
        "configured_character_count": len(configured.characters),
        "detected_character_ids": detected,
        "channel_character_ids": _character_ids_for_scope(registry, "channel"),
        "episode_character_ids": _character_ids_for_scope(registry, "episode"),
        "generated_character_ids": _character_ids_for_scope(registry, "generated"),
        "generic_character_ids": _character_ids_for_scope(registry, "generic"),
    }


def _character_ids_for_scope(registry: CharacterRegistry, scope: str) -> tuple[str, ...]:
    return tuple(profile.character_id for profile in registry.characters if profile.scope == scope)


def _store_registry_in_settings(context: PipelineContext, registry: CharacterRegistry) -> None:
    context.settings["characters"] = character_registry_to_config(registry)["characters"]


def _character_directed_registry(
    context: PipelineContext,
    state: PipelineState,
    registry: CharacterRegistry,
    *,
    configured: CharacterRegistry,
    agents: AgentRegistry | None,
) -> CharacterRegistry:
    agent = agents.get("character_director") if agents is not None else None
    if agent is None:
        return registry
    configured_ids = {profile.character_id for profile in configured.characters}
    result = agent.run(
        AgentInput(
            role="character_director",
            creative_brief=creative_brief_for_role(context, state, "character_director"),
            task="Build distinct canonical character identities and classify ensembles.",
            context={
                "profiles": tuple(
                    {
                        "character_id": profile.character_id,
                        "entity_type": profile.entity_type,
                        "description": profile.description,
                        "age": profile.age,
                        "wardrobe": profile.wardrobe,
                        "setting": profile.setting,
                        "configured": profile.character_id in configured_ids,
                    }
                    for profile in registry.characters
                )
            },
            constraints=(
                "preserve configured identity facts",
                "never classify a collective population as one identity",
                "return visibly distinct identity specifications for recurring people",
                "do not invent unsupported heritage or historical facts",
            ),
        )
    )
    intent = validated_intent(result, role="character_director", required_keys=("profiles",))
    raw_profiles = intent.get("profiles")
    if not isinstance(raw_profiles, (list, tuple)):
        return registry
    directed = {
        str(item.get("character_id") or "").strip(): item
        for item in raw_profiles
        if isinstance(item, dict) and str(item.get("character_id") or "").strip()
    }
    updated: list[CharacterProfile] = []
    for profile in registry.characters:
        if profile.character_id in configured_ids:
            updated.append(profile)
            continue
        raw = directed.get(profile.character_id)
        if raw is None:
            updated.append(profile)
            continue
        entity_type = str(raw.get("entity_type") or profile.entity_type)
        if _default_entity_type(profile.character_id) == "anonymous_ensemble":
            entity_type = "anonymous_ensemble"
        identity_raw = raw.get("identity_spec")
        identity_spec = (
            _identity_spec(
                profile.character_id,
                {
                    "entity_type": entity_type,
                    "identity_spec": identity_raw,
                    "age": profile.age,
                },
            )
            if entity_type not in {"anonymous_ensemble", "generic_extra"}
            else None
        )
        lock = "none" if entity_type in {"anonymous_ensemble", "generic_extra"} else profile.lock
        updated.append(
            replace(
                profile,
                entity_type=entity_type,  # type: ignore[arg-type]
                lock=lock,  # type: ignore[arg-type]
                scope="generic" if lock == "none" else profile.scope,
                description=(
                    str(raw.get("description")).strip()
                    if raw.get("description")
                    else _identity_description(profile.character_id, identity_spec, entity_type)
                ),
                identity_spec=identity_spec,
                wardrobe=(
                    str(raw.get("wardrobe")).strip() if raw.get("wardrobe") else profile.wardrobe
                ),
                setting=(
                    str(raw.get("setting")).strip() if raw.get("setting") else profile.setting
                ),
                profile_fingerprint=_profile_fingerprint(
                    profile.character_id, entity_type, identity_spec
                ),
            )
        )
    return CharacterRegistry(characters=tuple(updated))


def _validate_identity_registry(registry: CharacterRegistry) -> None:
    identities = tuple(
        profile
        for profile in registry.characters
        if profile.entity_type in {"named_identity", "recurring_role"}
        and profile.lock in {"soft", "high"}
    )
    incomplete = tuple(
        profile.character_id
        for profile in identities
        if profile.identity_spec is None or not profile.identity_spec.is_specific
    )
    if incomplete:
        raise ValueError(
            "Recurring character identity specification is incomplete: " + ", ".join(incomplete)
        )
    descriptions: dict[str, str] = {}
    duplicates: list[str] = []
    for profile in identities:
        normalized = re.sub(r"\W+", " ", profile.description or "").strip().lower()
        previous = descriptions.get(normalized)
        if normalized and previous is not None:
            duplicates.extend((previous, profile.character_id))
        elif normalized:
            descriptions[normalized] = profile.character_id
    if duplicates:
        raise ValueError(
            "Recurring characters must not share the same identity description: "
            + ", ".join(dict.fromkeys(duplicates))
        )


def _complete_identity_specs(registry: CharacterRegistry) -> CharacterRegistry:
    profiles: list[CharacterProfile] = []
    for profile in registry.characters:
        if (
            profile.entity_type in {"anonymous_ensemble", "generic_extra"}
            or profile.lock == "none"
            or profile.identity_spec is not None
        ):
            profiles.append(profile)
            continue
        spec = _identity_spec(
            profile.character_id,
            {
                "entity_type": profile.entity_type,
                "age": profile.age,
            },
        )
        profiles.append(
            replace(
                profile,
                identity_spec=spec,
                description=profile.description
                or _identity_description(profile.character_id, spec, profile.entity_type),
                profile_fingerprint=_profile_fingerprint(
                    profile.character_id, profile.entity_type, spec
                ),
            )
        )
    return CharacterRegistry(characters=tuple(profiles))
