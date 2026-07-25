from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from obify.characters import character_registry_to_config, load_character_registry
from obify.domain import (
    AssetPlan,
    AssetRequest,
    CharacterAppearance,
    CharacterProfile,
    CharacterRegistry,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState


@dataclass(frozen=True)
class CharacterPlanningStage:
    """Build the canonical cast and appearance map before reference generation."""

    name: str = "character_planning"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        configured = load_character_registry(
            context.project.root,
            context.settings.get("characters"),
        )
        registry = _planned_registry(state, configured)
        appearances = _character_appearances(state)
        state = _bind_appearances_to_asset_requests(state, appearances)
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
        return state.with_artifact("character_registry", payload).with_artifact(
            "character_appearances",
            appearances_payload,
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


def _planned_registry(state: PipelineState, configured: CharacterRegistry) -> CharacterRegistry:
    configured_ids = {profile.character_id for profile in configured.characters}
    detected = tuple(
        _detected_profile(character_id, data)
        for character_id, data in sorted(_character_occurrences(state).items())
        if character_id not in configured_ids
    )
    return CharacterRegistry(characters=(*configured.characters, *detected))


def _character_occurrences(state: PipelineState) -> dict[str, dict[str, Any]]:
    occurrences: dict[str, dict[str, Any]] = {}
    visual_requests = _visual_requests(state)
    if visual_requests:
        for request in visual_requests:
            for character_id in _metadata_character_ids(request.metadata):
                _record_character(
                    occurrences,
                    character_id,
                    source="asset_request",
                    scene_id=request.scene_id,
                    description=request.prompt,
                    metadata=request.metadata,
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


def _enrich_final_cast_occurrences(
    state: PipelineState, occurrences: dict[str, dict[str, Any]]
) -> None:
    if not occurrences:
        return
    if state.script is not None:
        for segment in state.script.segments:
            for character_id in _metadata_character_ids(segment.metadata):
                if character_id in occurrences:
                    _enrich_character(
                        occurrences[character_id],
                        segment.metadata.get("character_description")
                        or segment.metadata.get("visual_anchor"),
                        segment.metadata,
                    )
    if state.clips is not None:
        for clip in state.clips.clips:
            candidate_ids = _character_ids_from_value(clip.metadata.get("candidate_character_ids"))
            for character_id in (*candidate_ids, *clip.character_ids):
                if character_id in occurrences:
                    _enrich_character(occurrences[character_id], clip.visual_brief, clip.metadata)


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

    lock = "soft" if count > 1 or scene_count > 1 else "none"
    scope = "generated" if lock != "none" else "generic"
    description = next((item for item in data["descriptions"] if item), None)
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
        reference_count=1,
        reference_styles=(),
    )


def _character_appearances(state: PipelineState) -> tuple[CharacterAppearance, ...]:
    appearances: list[CharacterAppearance] = []
    visual_requests = _visual_requests(state)
    if visual_requests:
        for request in visual_requests:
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
    context.settings["characters"] = character_registry_to_config(registry)
