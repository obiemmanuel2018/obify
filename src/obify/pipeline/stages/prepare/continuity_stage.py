"""Bind ready character references to planned visual asset requests."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from obify.characters import load_character_registry
from obify.domain import (
    AssetPlan,
    CharacterIdentitySpec,
    CharacterProfile,
    CharacterReference,
    CharacterRegistry,
    ContinuityBinding,
    ContinuityPlan,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.quality.continuity_proof import build_continuity_proof_report


class ContinuityError(ValueError):
    """Raised when a production would violate an identity-continuity policy."""


@dataclass(frozen=True)
class ContinuityStage:
    """Enforce explicit ready references before any high-lock visual is generated."""

    name: str = "continuity"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.continuity is not None:
            updated = _apply_existing_continuity_to_requests(state)
            proof = build_continuity_proof_report(updated, project_root=context.project.root)
            _write_continuity_proof(context, proof)
            return updated.with_artifact("continuity_proof", proof)
        configured_registry = _with_generated_reference_registry(
            context,
            load_character_registry(context.project.root, context.settings.get("characters")),
        )
        registry = _production_character_registry(state, configured_registry)
        if state.assets is None:
            updated = state.with_continuity(
                ContinuityPlan(
                    characters=registry.characters,
                    metadata={
                        "request_count": 0,
                        **_registry_metadata(registry, configured_registry),
                    },
                )
            )
            proof = build_continuity_proof_report(updated, project_root=context.project.root)
            _write_continuity_proof(context, proof)
            return updated.with_artifact("continuity_proof", proof)

        production_anchors = (
            {
                anchor.anchor_id: anchor
                for anchor in state.visual_plan.anchors.anchors
            }
            if state.visual_plan is not None
            else {}
        )
        bindings: list[ContinuityBinding] = []
        requests = []
        for request in state.assets.requests:
            if request.kind not in {"image", "video"}:
                requests.append(request)
                continue
            character_ids = _character_ids(request.metadata)
            planned_anchor_ids = tuple(request.metadata.get("planned_anchor_ids") or ())
            if not character_ids and not planned_anchor_ids:
                requests.append(request)
                continue
            profiles = []
            for character_id in character_ids:
                profile = registry.get(character_id)
                if profile is None:
                    profile = _anonymous_extra_profile(character_id)
                profiles.append(profile)
            cast = _cast_by_id(request.metadata)
            managed_profiles = tuple(
                profile
                for profile in profiles
                if _appearance_requires_reference(profile, cast.get(profile.character_id, {}))
            )
            lock = _highest_lock(tuple(profile.lock for profile in managed_profiles))
            selected_references = tuple(
                (profile, _references_for_appearance(profile)) for profile in managed_profiles
            )
            character_reference_images = tuple(
                path for _profile, identity_paths in selected_references for path in identity_paths
            )
            visual_anchors = tuple(
                production_anchors[anchor_id]
                for anchor_id in planned_anchor_ids
                if anchor_id in production_anchors
                and production_anchors[anchor_id].kind != "character"
            )
            missing_anchor_ids = tuple(
                anchor_id
                for anchor_id in planned_anchor_ids
                if anchor_id not in production_anchors
                or production_anchors[anchor_id].status != "ready"
                or not production_anchors[anchor_id].path
            )
            if missing_anchor_ids:
                raise ContinuityError(
                    f"{request.request_id}: production anchor(s) "
                    + ", ".join(missing_anchor_ids)
                    + " are not technically ready"
                )
            production_reference_images = tuple(
                anchor.path for anchor in visual_anchors if anchor.path is not None
            )
            reference_images = tuple(
                dict.fromkeys((*character_reference_images, *production_reference_images))
            )
            reference_set_ids = tuple(
                profile.reference_set_id
                for profile in managed_profiles
                if profile.reference_set_id is not None
            )
            missing_required = tuple(
                profile.character_id
                for profile, identity_paths in selected_references
                if not identity_paths or profile.status != "ready"
            )
            if missing_required:
                raise ContinuityError(
                    f"{request.request_id}: continuity-managed character(s) "
                    + ", ".join(missing_required)
                    + " require ready reference_images that passed technical validation"
                )
            reference_manifest_entries: list[str] = []
            for profile, identity_paths in selected_references:
                reference_manifest_entries.extend(
                    f"Reference image {{index}} -> {profile.character_id}, identity only"
                    for _path in identity_paths
                )
            reference_manifest_entries.extend(
                f"Reference image {{index}} -> {anchor.anchor_id}, {anchor.kind} continuity"
                for anchor in visual_anchors
            )
            reference_manifest = tuple(
                entry.format(index=index)
                for index, entry in enumerate(reference_manifest_entries, start=1)
            )
            binding = ContinuityBinding(
                request_id=request.request_id,
                character_ids=character_ids,
                lock=lock,
                reference_images=reference_images,
                reference_set_ids=reference_set_ids,
                required_reference_images=reference_images,
                reference_manifest=reference_manifest,
            )
            bindings.append(binding)
            prompt = _scene_prompt_without_continuity_sections(request.prompt)
            prompt = _prompt_with_character_appearance_contract(prompt, profiles, cast)
            prompt = _prompt_with_reference_manifest(prompt, reference_manifest)
            prompt = _prompt_with_ensemble_profiles(prompt, profiles)
            requests.append(
                replace(
                    request,
                    prompt=prompt,
                    metadata={
                        **_metadata_without_legacy_reference_rule(request.metadata),
                        "character_ids": character_ids,
                        "continuity_lock": lock,
                        "reference_images": reference_images,
                        "reference_set_ids": reference_set_ids,
                        "required_reference_images": reference_images,
                        "reference_manifest": reference_manifest,
                        "character_reference_images": {
                            profile.character_id: identity_paths
                            for profile, identity_paths in selected_references
                            if identity_paths
                        },
                        "look_reference_images": {
                            anchor.subject_id: (anchor.path,)
                            for anchor in visual_anchors
                            if anchor.kind == "look" and anchor.path
                        },
                        "location_reference_images": {
                            anchor.subject_id: (anchor.path,)
                            for anchor in visual_anchors
                            if anchor.kind == "location" and anchor.path
                        },
                        "prop_reference_images": {
                            anchor.subject_id: (anchor.path,)
                            for anchor in visual_anchors
                            if anchor.kind == "prop" and anchor.path
                        },
                        "production_anchor_ids": planned_anchor_ids,
                        "character_reference_set_ids": {
                            profile.character_id: profile.reference_set_id
                            for profile in managed_profiles
                            if profile.reference_set_id is not None
                        },
                        "continuity_profile_sources": tuple(profile.source for profile in profiles),
                        "continuity_reference_ready": all(
                            bool(identity_paths) and profile.status == "ready"
                            for profile, identity_paths in selected_references
                        ),
                        "ensemble_profiles": tuple(
                            _ensemble_payload(profile)
                            for profile in profiles
                            if profile.entity_type == "anonymous_ensemble"
                        ),
                        "continuity_character_prominence": request.metadata.get(
                            "character_prominence", {}
                        ),
                        "continuity_face_visibility": request.metadata.get(
                            "character_face_visibility", {}
                        ),
                        "character_appearance_contract": _appearance_contract_payload(
                            profiles, cast
                        ),
                        **_character_reference_metadata(reference_images),
                    },
                )
            )
        plan = AssetPlan(
            requests=tuple(requests), assets=state.assets.assets, metadata=state.assets.metadata
        )
        continuity = ContinuityPlan(
            characters=registry.characters,
            bindings=tuple(bindings),
            metadata={
                "request_count": len(bindings),
                **_registry_metadata(registry, configured_registry),
                "high_lock_request_count": sum(binding.lock == "high" for binding in bindings),
                "review": _continuity_review(bindings, registry),
            },
        )
        updated = state.with_assets(plan).with_continuity(continuity)
        proof = build_continuity_proof_report(updated, project_root=context.project.root)
        _write_continuity_proof(context, proof)
        return updated.with_artifact("continuity_proof", proof)


def _apply_existing_continuity_to_requests(state: PipelineState) -> PipelineState:
    if state.assets is None or state.continuity is None:
        return state
    bindings = {binding.request_id: binding for binding in state.continuity.bindings}
    profiles = {profile.character_id: profile for profile in state.continuity.characters}
    requests = []
    changed = False
    for request in state.assets.requests:
        binding = bindings.get(request.request_id)
        if binding is None:
            requests.append(request)
            continue
        bound_profiles = tuple(
            profiles[character_id]
            for character_id in binding.character_ids
            if character_id in profiles
        )
        reference_images = tuple(binding.reference_images)
        prompt = _scene_prompt_without_continuity_sections(request.prompt)
        prompt = _prompt_with_character_appearance_contract(
            prompt,
            list(bound_profiles),
            _cast_by_id(request.metadata),
        )
        metadata = {
            **_metadata_without_legacy_reference_rule(request.metadata),
            "character_ids": tuple(binding.character_ids),
            "continuity_lock": binding.lock,
            "reference_images": reference_images,
            "reference_set_ids": tuple(binding.reference_set_ids),
            "character_reference_images": {
                profile.character_id: profile.reference_images
                for profile in bound_profiles
                if profile.reference_images
            },
            "character_reference_set_ids": {
                profile.character_id: profile.reference_set_id
                for profile in bound_profiles
                if profile.reference_set_id is not None
            },
            "continuity_profile_sources": tuple(profile.source for profile in bound_profiles),
            "continuity_reference_ready": all(
                bool(profile.reference_images) and profile.status != "rejected"
                for profile in bound_profiles
            ),
            "continuity_character_prominence": request.metadata.get("character_prominence", {}),
            "continuity_face_visibility": request.metadata.get("character_face_visibility", {}),
            "character_appearance_contract": _appearance_contract_payload(
                list(bound_profiles),
                _cast_by_id(request.metadata),
            ),
            **_character_reference_metadata(reference_images),
        }
        rebound = replace(request, prompt=prompt, metadata=metadata)
        changed = changed or rebound != request
        requests.append(rebound)
    if not changed:
        return state
    return state.with_assets(
        AssetPlan(
            requests=tuple(requests),
            assets=state.assets.assets,
            metadata=state.assets.metadata,
        )
    )


def _character_ids(metadata: dict) -> tuple[str, ...]:
    raw = metadata.get("character_ids", metadata.get("visible_characters", ()))
    if isinstance(raw, str):
        raw = (raw,)
    if not isinstance(raw, (list, tuple)):
        raise ContinuityError("character_ids must be a string or list of strings")
    values = tuple(str(value).strip() for value in raw if str(value).strip())
    return tuple(dict.fromkeys(values))


def _highest_lock(locks: tuple[str, ...]) -> str:
    order = {"none": 0, "soft": 1, "high": 2}
    return max(locks, key=lambda lock: order[lock]) if locks else "none"


def _scene_prompt_without_continuity_sections(prompt: str | None) -> str | None:
    if not prompt:
        return prompt
    cleaned = prompt.strip()
    lowered = cleaned.lower()
    starts = tuple(
        index
        for marker in (
            "## character reference rules",
            "### character reference rules",
            "character reference rules:",
            "character reference rule:",
            "## character appearance contract",
            "### character appearance contract",
            "## ordered reference manifest",
            "### ordered reference manifest",
            "## ensemble population rules",
            "### ensemble population rules",
        )
        if (index := lowered.find(marker)) >= 0
    )
    if starts:
        cleaned = cleaned[: min(starts)].strip()
    return cleaned


def _character_reference_metadata(reference_images: tuple[str, ...]) -> dict[str, str]:
    if not reference_images:
        return {}
    return {"character_reference_mode": "identity_only"}


def _metadata_without_legacy_reference_rule(metadata: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in metadata.items()
        if key not in {"character_reference_rule", "character_reference_rule_applied"}
    }


def _prompt_with_character_appearance_contract(
    prompt: str | None,
    profiles: list[CharacterProfile] | tuple[CharacterProfile, ...],
    cast: dict[str, dict[str, Any]],
) -> str | None:
    payload = _appearance_contract_payload(profiles, cast)
    if not prompt or not payload:
        return prompt
    lines = []
    for item in payload:
        details = [
            f"{item['character_id']}: {item['entity_type']}",
            f"prominence={item['prominence']}",
            f"face_visibility={item['face_visibility']}",
        ]
        if item.get("identity_anchor"):
            details.append(
                "identity_anchor=preserve same face, hair, build, and distinctive markers"
            )
        if item.get("look_id"):
            details.append(f"look_id={item['look_id']}")
        if item.get("moment_id"):
            details.append(f"moment_id={item['moment_id']}")
        if item.get("state_tags"):
            details.append("state=" + ", ".join(item["state_tags"]))
        if item.get("held_props"):
            details.append("held_props=" + ", ".join(item["held_props"]))
        lines.append("- " + "; ".join(details))
    return prompt + "\n\n## Character Appearance Contract\n" + "\n".join(lines)


def _appearance_contract_payload(
    profiles: list[CharacterProfile] | tuple[CharacterProfile, ...],
    cast: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any], ...]:
    payload: list[dict[str, Any]] = []
    for profile in profiles:
        member = cast.get(profile.character_id, {})
        if not member:
            continue
        payload.append(
            {
                "character_id": profile.character_id,
                "entity_type": profile.entity_type,
                "prominence": str(member.get("prominence") or "primary"),
                "face_visibility": str(member.get("face_visibility") or "unknown"),
                "continuity_mode": str(member.get("continuity_mode") or "preferred"),
                "identity_anchor": _recurring_identity_anchor_required(profile, member),
                "look_id": _optional_string(member.get("look_id")),
                "moment_id": _optional_string(member.get("moment_id")),
                "state_tags": _string_tuple(member.get("state_tags")),
                "held_props": _string_tuple(member.get("held_props")),
            }
        )
    return tuple(payload)


def _production_character_registry(
    state: PipelineState, configured: CharacterRegistry
) -> CharacterRegistry:
    """Use configured/generated references plus clearly recurring inferred cast."""

    configured_ids = {profile.character_id for profile in configured.characters}
    inferred = tuple(
        _inferred_profile(character_id, data)
        for character_id, data in sorted(_character_occurrences(state).items())
        if character_id not in configured_ids and _is_canonical_inference(character_id, data)
    )
    return CharacterRegistry(characters=(*configured.characters, *inferred))


def _is_canonical_inference(character_id: str, data: dict[str, Any]) -> bool:
    entity_type = str(data.get("entity_type") or _default_entity_type(character_id))
    if entity_type in {"anonymous_ensemble", "generic_extra"}:
        return False
    continuity_mode = data.get("continuity_mode")
    if continuity_mode == "off":
        return False
    if continuity_mode == "required":
        return True
    count = int(data.get("count") or 0)
    scene_count = len(data.get("scene_ids") or ())
    sources = data.get("sources") or set()
    return count > 1 or scene_count > 1 or len(sources) > 1


def _anonymous_extra_profile(character_id: str) -> CharacterProfile:
    """Represent an unconfigured visible person without assigning an identity."""

    return CharacterProfile(
        character_id=character_id,
        scope="generic",
        lock="none",
        status="draft",
        source="inferred",
        reference_count=0,
        entity_type="generic_extra",
    )


def _character_occurrences(state: PipelineState) -> dict[str, dict[str, Any]]:
    occurrences: dict[str, dict[str, Any]] = {}
    if state.script is not None:
        for segment in state.script.segments:
            ids = _character_ids(segment.metadata)
            for character_id in ids:
                _record_character(
                    occurrences,
                    character_id,
                    source="script",
                    scene_id=segment.scene_id,
                    description=segment.metadata.get("character_description")
                    or segment.metadata.get("visual_anchor"),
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
            for character_id in _character_ids(request.metadata):
                cast_member = _cast_by_id(request.metadata).get(character_id, {})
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
        if isinstance(traits, str):
            entry["traits"].add(traits)
        elif isinstance(traits, (list, tuple)):
            entry["traits"].update(str(value) for value in traits if str(value).strip())
    for key in ("wardrobe", "age", "setting"):
        if entry[key] is None and metadata.get(key):
            entry[key] = str(metadata[key])


def _inferred_profile(character_id: str, data: dict[str, Any]) -> CharacterProfile:
    count = int(data["count"])
    scene_count = len(data["scene_ids"])
    continuity_mode = data.get("continuity_mode")
    lock = (
        "high"
        if continuity_mode == "required"
        else "soft"
        if count > 1 or scene_count > 1
        else "none"
    )
    description = next((item for item in data["descriptions"] if item), None)
    entity_type = str(data.get("entity_type") or _default_entity_type(character_id))
    return CharacterProfile(
        character_id=character_id,
        scope="generated",
        lock=lock,
        status="needs_reference" if lock in {"high", "soft"} else "draft",
        description=description,
        traits=tuple(sorted(data["traits"])),
        wardrobe=data["wardrobe"],
        age=data["age"],
        setting=data["setting"],
        approved=False,
        source="inferred",
        reference_count=1,
        reference_styles=(),
        entity_type=entity_type,  # type: ignore[arg-type]
    )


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


def _registry_metadata(
    registry: CharacterRegistry, configured: CharacterRegistry
) -> dict[str, object]:
    configured_ids = {profile.character_id for profile in configured.characters}
    inferred_ids = tuple(
        profile.character_id
        for profile in registry.characters
        if profile.character_id not in configured_ids
    )
    high_lock_ids = tuple(
        profile.character_id for profile in registry.characters if profile.lock == "high"
    )
    ready_reference_ids = tuple(
        profile.character_id
        for profile in registry.characters
        if profile.reference_images and profile.status != "rejected"
    )
    low_lock_ids = tuple(
        profile.character_id for profile in registry.characters if profile.lock in {"none", "soft"}
    )
    return {
        "registry_character_count": len(registry.characters),
        "configured_character_count": len(configured.characters),
        "inferred_character_ids": inferred_ids,
        "high_lock_character_ids": high_lock_ids,
        "ready_reference_character_ids": ready_reference_ids,
        "low_lock_character_ids": low_lock_ids,
    }


def _with_generated_reference_registry(
    context: PipelineContext, configured: CharacterRegistry
) -> CharacterRegistry:
    path = context.cache.plan_artifact("character-reference-plan")
    if not path.exists():
        return configured
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return configured
    raw_characters = data.get("characters") if isinstance(data, dict) else None
    if not isinstance(raw_characters, list):
        return configured
    profiles = {profile.character_id: profile for profile in configured.characters}
    for raw in raw_characters:
        profile = _profile_from_character_reference_plan(raw)
        if profile is not None:
            profiles[profile.character_id] = profile
    return CharacterRegistry(characters=tuple(profiles[key] for key in sorted(profiles)))


def _profile_from_character_reference_plan(raw: object) -> CharacterProfile | None:
    if not isinstance(raw, dict):
        return None
    character_id = raw.get("character_id")
    if not isinstance(character_id, str) or not character_id.strip():
        return None
    references = raw.get("reference_images") or ()
    if isinstance(references, str):
        references = (references,)
    if not isinstance(references, (list, tuple)):
        references = ()
    references = tuple(str(path) for path in references if str(path).strip())
    active_references = tuple(path for path in references if Path(path).is_file())
    status = raw.get("status")
    if len(active_references) != len(references) and status in {"approved", "ready"}:
        status = None
    traits = raw.get("traits") or ()
    if isinstance(traits, str):
        traits = (traits,)
    identity_raw = raw.get("identity_spec")
    identity_spec = None
    if isinstance(identity_raw, dict):
        identity_spec = CharacterIdentitySpec(
            age_band=_optional_string(identity_raw.get("age_band")),
            presentation=_optional_string(identity_raw.get("presentation")),
            heritage=_optional_string(identity_raw.get("heritage")),
            complexion=_optional_string(identity_raw.get("complexion")),
            face_shape=_optional_string(identity_raw.get("face_shape")),
            eyes=_optional_string(identity_raw.get("eyes")),
            brows=_optional_string(identity_raw.get("brows")),
            nose=_optional_string(identity_raw.get("nose")),
            hair=_optional_string(identity_raw.get("hair")),
            build=_optional_string(identity_raw.get("build")),
            distinctive_markers=_string_tuple(identity_raw.get("distinctive_markers")),
            avoid_similarity_to=_string_tuple(identity_raw.get("avoid_similarity_to")),
        )
    typed_references = tuple(
        CharacterReference(
            reference_id=str(item.get("reference_id") or f"{character_id}-reference-{index:02d}"),
            character_id=str(item.get("character_id") or character_id),
            path=str(item.get("path") or ""),
            reference_type=str(item.get("reference_type") or "identity"),  # type: ignore[arg-type]
            fingerprint=_optional_string(item.get("fingerprint")),
            status=str(item.get("status") or "needs_reference"),  # type: ignore[arg-type]
            look_id=_optional_string(item.get("look_id")),
            moment_id=_optional_string(item.get("moment_id")),
            model=_optional_string(item.get("model")),
            provider=_optional_string(item.get("provider")),
            attempt=int(item.get("attempt") or 1),
            metadata=dict(item.get("metadata") or {}),
        )
        for index, item in enumerate(raw.get("references") or (), start=1)
        if isinstance(item, dict) and str(item.get("path") or "").strip()
    )
    return CharacterProfile(
        character_id=character_id.strip(),
        scope=str(raw.get("scope") or "generated"),  # type: ignore[arg-type]
        lock=str(raw.get("lock") or "soft"),  # type: ignore[arg-type]
        status=_reference_status(status, active_references),  # type: ignore[arg-type]
        aliases=tuple(str(value) for value in raw.get("aliases") or () if str(value).strip()),
        reference_images=active_references,
        reference_set_id=str(raw["reference_set_id"]) if raw.get("reference_set_id") else None,
        description=str(raw["description"]) if raw.get("description") else None,
        traits=tuple(str(value) for value in traits if str(value).strip()),
        wardrobe=str(raw["wardrobe"]) if raw.get("wardrobe") else None,
        age=str(raw["age"]) if raw.get("age") else None,
        setting=str(raw["setting"]) if raw.get("setting") else None,
        approved=bool(raw.get("approved") and active_references),
        source=str(raw.get("source") or "generated_reference"),
        version=int(raw.get("version") or 1),
        reference_count=int(raw.get("reference_count") or 1),
        reference_styles=tuple(
            str(value) for value in raw.get("reference_styles") or () if str(value).strip()
        ),
        entity_type=str(raw.get("entity_type") or "named_identity"),  # type: ignore[arg-type]
        identity_spec=identity_spec,
        references=typed_references,
        profile_fingerprint=(
            str(raw["profile_fingerprint"]) if raw.get("profile_fingerprint") else None
        ),
    )


def _optional_string(value: object) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


def _string_tuple(value: object) -> tuple[str, ...]:
    if isinstance(value, str):
        value = (value,)
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(str(item).strip() for item in value if str(item).strip())


def _cast_by_id(metadata: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw = metadata.get("cast")
    if not isinstance(raw, (list, tuple)):
        return {}
    result: dict[str, dict[str, Any]] = {}
    for item in raw:
        if not isinstance(item, dict):
            continue
        entity_id = item.get("entity_id") or item.get("character_id")
        if isinstance(entity_id, str) and entity_id.strip():
            result[entity_id.strip()] = item
    return result


def _appearance_requires_reference(profile: CharacterProfile, cast: dict[str, Any]) -> bool:
    if profile.entity_type in {"anonymous_ensemble", "generic_extra"}:
        return False
    mode = str(cast.get("continuity_mode") or "preferred")
    visibility = str(cast.get("face_visibility") or "unknown")
    if mode == "required":
        return True
    if profile.lock not in {"soft", "high"}:
        return False
    if mode == "off" or visibility in {"hidden", "none"}:
        return _recurring_identity_anchor_required(profile, cast)
    return True


def _recurring_identity_anchor_required(profile: CharacterProfile, cast: dict[str, Any]) -> bool:
    if profile.lock not in {"soft", "high"}:
        return False
    if profile.entity_type not in {"named_identity", "recurring_role"}:
        return False
    prominence = str(cast.get("prominence") or "primary")
    visibility = str(cast.get("face_visibility") or "unknown")
    if prominence in {"background", "ambient", "crowd"} and visibility in {"hidden", "none"}:
        return False
    return prominence in {"primary", "secondary", "foreground", "hero"} or visibility in {
        "clear",
        "partial",
        "profile",
        "unknown",
    }


def _references_for_appearance(
    profile: CharacterProfile,
) -> tuple[str, ...]:
    if not profile.references:
        return tuple(profile.reference_images[:1])
    return tuple(
        item.path
        for item in profile.references
        if item.reference_type == "identity"
        and item.status == "ready"
        and Path(item.path).is_file()
    )[:1]


def _reference_owner(path: str, profiles: tuple[CharacterProfile, ...]) -> str:
    return next(
        (profile.character_id for profile in profiles if path in profile.reference_images),
        "unknown character",
    )


def _prompt_with_reference_manifest(prompt: str | None, manifest: tuple[str, ...]) -> str | None:
    if not prompt or not manifest:
        return prompt
    return prompt + "\n\n## Ordered Reference Manifest\n" + "\n".join(manifest)


def _ensemble_payload(profile: CharacterProfile) -> dict[str, object]:
    return {
        "ensemble_id": profile.character_id,
        "facial_variety": "clearly varied facial structures",
        "hair_variety": "varied hair textures and styles",
        "build_variety": "varied body builds",
        "wardrobe_range": profile.wardrobe,
        "era": profile.setting,
        "forbidden": (
            "duplicate faces",
            "cloned people",
            "named-character face leakage",
        ),
    }


def _prompt_with_ensemble_profiles(
    prompt: str | None, profiles: list[CharacterProfile]
) -> str | None:
    ensembles = tuple(
        profile.character_id for profile in profiles if profile.entity_type == "anonymous_ensemble"
    )
    if not prompt or not ensembles:
        return prompt
    return (
        prompt
        + "\n\n## Ensemble Population Rules\n"
        + "Anonymous ensemble(s) "
        + ", ".join(ensembles)
        + " must contain clearly different people: varied ages, facial structures, hair, and builds. "
        "Do not repeat one face, clone a person, or copy any named character's identity into the crowd."
    )


def _continuity_review(
    bindings: list[ContinuityBinding], registry: CharacterRegistry
) -> dict[str, object]:
    bound_ids = tuple(
        dict.fromkeys(
            character_id for binding in bindings for character_id in binding.character_ids
        )
    )
    unreferenced_soft_ids = tuple(
        profile.character_id
        for profile in registry.characters
        if profile.character_id in bound_ids
        and profile.lock == "soft"
        and not profile.reference_images
    )
    return {
        "status": "ready",
        "bound_character_ids": bound_ids,
        "soft_lock_without_reference_ids": unreferenced_soft_ids,
        "binding_count": len(bindings),
    }


def _reference_status(status: object, references: object) -> str:
    if status == "approved":
        return "ready"
    if isinstance(status, str) and status.strip():
        return status.strip()
    return "ready" if references else "needs_reference"


def _write_continuity_proof(context: PipelineContext, proof: dict[str, Any]) -> None:
    context.ensure_structure()
    context.manifests.write_json(context.cache.plan_artifact("continuity-proof"), proof)
