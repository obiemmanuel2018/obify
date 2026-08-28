"""Minimal character profile, reference, and shot attachment stage."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import re
from typing import Any

from obify.characters.registry import load_character_catalog
from obify.domain import AssetPlan, AssetReference, AssetRequest, CharacterCatalog, CharacterProfile
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.prepare.assets.providers import AssetProvider
from obify.pipeline.stages.prepare.visuals.prompts import (
    apply_prompt_style,
    build_style_lock,
    compile_visual_language,
)


class CharacterStageError(ValueError):
    """Raised when named character references cannot be prepared safely."""


@dataclass(frozen=True)
class CharacterStage:
    """Create one profile/reference per named character and attach it to shots."""

    provider: AssetProvider
    name: str = "characters"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.assets is None:
            return state.with_characters(CharacterCatalog())
        configured = _merged_catalog(
            load_character_catalog(context.project.root, context.settings.get("characters")),
            state.characters,
        )
        visual_language = compile_visual_language(context.settings)
        base_requests = tuple(
            request for request in state.assets.requests if request.metadata.get("stage") != self.name
        )
        character_ids = _named_character_ids(base_requests, configured)
        profiles = _profiles_for_requests(
            base_requests, configured, character_ids, context.project.root
        )
        reference_requests: list[AssetRequest] = []
        reference_request_ids: dict[str, str] = {}
        for profile in profiles:
            path = Path(profile.reference_image)
            if path.exists():
                continue
            request_id = f"character-reference-{profile.character_id}"
            reference_request_ids[profile.character_id] = request_id
            reference_requests.append(
                AssetRequest(
                    request_id=request_id,
                    kind="image",
                    prompt=_reference_prompt(profile, visual_language),
                    required=True,
                    purpose="character_reference",
                    character_ids=(profile.character_id,),
                    output_path=profile.reference_image,
                    metadata={
                        "stage": self.name,
                        "character_id": profile.character_id,
                        "visual_style_lock": build_style_lock(visual_language),
                        "visual_style_lock_version": 5,
                    },
                )
            )
        _validate_reference_capacity(self.provider, base_requests, profiles)
        requests = _attach_references(
            base_requests,
            profiles,
            reference_request_ids,
        )
        plan = AssetPlan(
            requests=tuple((*reference_requests, *requests)),
            assets=state.assets.assets,
            metadata={
                **state.assets.metadata,
                "character_request_count": len(reference_requests),
                "character_profile_count": len(profiles),
            },
        )
        return state.with_characters(CharacterCatalog(profiles=profiles)).with_assets(plan)



def _merged_catalog(configured: CharacterCatalog, discovered: CharacterCatalog | None) -> CharacterCatalog:
    """Configured profiles stay authoritative; discovery fills missing identities."""
    profiles = {profile.character_id: profile for profile in configured.profiles}
    for profile in discovered.profiles if discovered is not None else ():
        profiles.setdefault(profile.character_id, profile)
    return CharacterCatalog(profiles=tuple(profiles.values()))

def _named_character_ids(
    requests: tuple[AssetRequest, ...], configured: CharacterCatalog
) -> tuple[str, ...]:
    configured_ids = {profile.character_id for profile in configured.profiles}
    ids: list[str] = []
    for request in requests:
        if request.kind not in {"image", "video"}:
            continue
        cast = _cast_by_id(request.metadata)
        for character_id in request.character_ids or _metadata_character_ids(request.metadata):
            member = cast.get(character_id, {})
            if character_id in configured_ids or _is_named(member, character_id):
                if character_id not in ids:
                    ids.append(character_id)
    return tuple(ids)


def _profiles_for_requests(
    requests: tuple[AssetRequest, ...],
    configured: CharacterCatalog,
    character_ids: tuple[str, ...],
    project_root: Path,
) -> tuple[CharacterProfile, ...]:
    profiles: list[CharacterProfile] = []
    for character_id in character_ids:
        profile = configured.get(character_id)
        if profile is None:
            profile = _infer_profile(character_id, requests, project_root)
        profiles.append(profile)
    return tuple(profiles)


def _infer_profile(character_id: str, requests: tuple[AssetRequest, ...], project_root: Path) -> CharacterProfile:
    for request in requests:
        if character_id not in (request.character_ids or _metadata_character_ids(request.metadata)):
            continue
        member = _cast_by_id(request.metadata).get(character_id, {})
        description = member.get("visual_description") or member.get("description")
        if not isinstance(description, str) or not description.strip():
            description = request.metadata.get("visual_brief") or request.prompt or request.metadata.get("narration")
        if not isinstance(description, str) or not description.strip():
            raise CharacterStageError(
                f"{character_id}: named character needs visual_description or shot context"
            )
        name = member.get("name") or _display_name(character_id)
        reference = _generated_reference(project_root, character_id)
        return CharacterProfile(
            character_id=character_id,
            name=str(name).strip(),
            visual_description=str(description).strip(),
            scope="episode",
            reference_image=reference,
            source="inferred",
        )
    raise CharacterStageError(f"{character_id}: could not infer a character profile")


def _generated_reference(project_root: Path, character_id: str) -> str:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]+", "-", character_id).strip("-") or "character"
    return str(project_root / "assets" / "characters" / safe_id / "reference.png")


def _attach_references(
    requests: tuple[AssetRequest, ...],
    profiles: tuple[CharacterProfile, ...],
    reference_request_ids: dict[str, str],
) -> tuple[AssetRequest, ...]:
    by_id = {profile.character_id: profile for profile in profiles}
    updated: list[AssetRequest] = []
    for request in requests:
        ids = tuple(
            character_id
            for character_id in (request.character_ids or _metadata_character_ids(request.metadata))
            if character_id in by_id
        )
        if not ids:
            updated.append(request)
            continue
        references = tuple(by_id[character_id].reference_image for character_id in ids)
        dependencies = tuple(
            reference_request_ids[character_id]
            for character_id in ids
            if character_id in reference_request_ids
        )
        updated.append(
            replace(
                request,
                character_ids=ids,
                reference_images=references,
                references=tuple(
                    AssetReference(
                        path=by_id[character_id].reference_image,
                        role="character_identity",
                        character_id=character_id,
                    )
                    for character_id in ids
                ),
                depends_on_request_ids=dependencies,
            )
        )
    return tuple(updated)


def _validate_reference_capacity(
    provider: AssetProvider,
    requests: tuple[AssetRequest, ...],
    profiles: tuple[CharacterProfile, ...],
) -> None:
    profile_ids = {profile.character_id for profile in profiles}
    capacity = _provider_capacity(provider)
    if capacity is None:
        return
    for request in requests:
        ids = tuple(
            character_id
            for character_id in (request.character_ids or _metadata_character_ids(request.metadata))
            if character_id in profile_ids
        )
        if len(ids) > capacity:
            raise CharacterStageError(
                f"{request.request_id}: {len(ids)} character references exceed provider capacity {capacity}"
            )


def _provider_capacity(provider: object) -> int | None:
    routed = getattr(provider, "providers", None)
    if isinstance(routed, dict) and routed.get("image") is not None:
        provider = routed["image"]
    image_provider = getattr(provider, "image_provider", None)
    if image_provider is not None:
        provider = image_provider
    effective = getattr(provider, "effective_reference_capacity", None)
    if callable(effective):
        value = effective()
        return int(value) if isinstance(value, int) and value >= 0 else None
    value = getattr(provider, "max_reference_images", None)
    if callable(value):
        value = value()
    return int(value) if isinstance(value, int) and value >= 0 else None


def _reference_prompt(profile: CharacterProfile, visual_language: dict[str, Any]) -> str:
    prompt = (
        "Create one neutral head-and-shoulders identity portrait for the same recurring character. "
        "Use a clean pose, clear face, neutral background, and a stable, reference-ready design. "
        f"Character: {profile.name}. Appearance: {profile.visual_description}."
    )
    return apply_prompt_style(prompt, visual_language, include_human=True)


def _cast_by_id(metadata: dict[str, Any]) -> dict[str, dict[str, Any]]:
    cast = metadata.get("cast")
    if not isinstance(cast, (list, tuple)):
        return {}
    result: dict[str, dict[str, Any]] = {}
    for item in cast:
        if not isinstance(item, dict):
            continue
        character_id = item.get("entity_id") or item.get("character_id")
        if isinstance(character_id, str) and character_id.strip():
            result[character_id.strip()] = item
    return result


def _is_named(member: dict[str, Any], character_id: str) -> bool:
    entity_type = str(member.get("entity_type") or member.get("type") or "").strip().lower()
    if entity_type in {"generic_extra", "anonymous_ensemble", "generic", "group", "ensemble"}:
        return False
    normalized = re.sub(r"[^a-z0-9]+", " ", character_id.lower()).split()
    return not normalized or normalized[0] not in {"generic", "extra", "anon", "anonymous", "unknown"}


def _metadata_character_ids(metadata: dict[str, Any]) -> tuple[str, ...]:
    raw = metadata.get("character_ids")
    if isinstance(raw, str):
        return (raw.strip(),) if raw.strip() else ()
    if isinstance(raw, (list, tuple)):
        return tuple(str(value).strip() for value in raw if str(value).strip())
    return ()


def _display_name(character_id: str) -> str:
    return " ".join(part.capitalize() for part in re.split(r"[_-]+", character_id) if part)
