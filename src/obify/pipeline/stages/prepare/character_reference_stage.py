from __future__ import annotations

from dataclasses import dataclass, replace
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from obify.characters import character_registry_to_config, load_character_registry
from obify.domain import (
    AssetRequest,
    CharacterProfile,
    CharacterReference,
    CharacterRegistry,
)
from obify.pipeline.context import PipelineContext
from obify.pipeline.stages.prepare.asset_stage import AssetProvider, PlaceholderAssetProvider
from obify.pipeline.state import PipelineState


DEFAULT_REFERENCE_STYLES = (
    "single clean face identity reference portrait",
)


@dataclass(frozen=True)
class CharacterReferenceStage:
    """Create missing character reference images before visual generation."""

    provider: AssetProvider = PlaceholderAssetProvider()
    name: str = "character_reference"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.assets is None or not state.assets.requests:
            return state

        configured = load_character_registry(
            context.project.root, context.settings.get("characters")
        )
        referenced_ids = _referenced_character_ids(state)
        if not referenced_ids:
            _write_plan(context, configured, generated=())
            return state.with_artifact(
                "character_reference", {"generated_count": 0, "character_ids": ()}
            )

        continuity_policy = getattr(
            context.settings.get("generation_policy"), "continuity_quality", None
        )
        invalidate_legacy = (
            getattr(continuity_policy, "generated_reference_migration", "invalidate")
            == "invalidate"
        )
        active_configured, lifecycle = _active_reference_registry(
            configured, invalidate_legacy=invalidate_legacy
        )
        profiles_by_id = {profile.character_id: profile for profile in active_configured.characters}
        generated: list[CharacterProfile] = []
        for character_id in referenced_ids:
            profile = profiles_by_id.get(character_id)
            if (
                profile is None
                or profile.lock == "none"
                or profile.scope == "generic"
                or profile.status == "rejected"
                or _has_required_reference_candidates(
                    profile, context=context, provider=self.provider
                )
            ):
                continue
            generated.append(
                _generate_reference(context, profile, provider=self.provider)
            )

        if generated:
            updated_profiles = {
                profile.character_id: profile for profile in active_configured.characters
            }
            updated_profiles.update({profile.character_id: profile for profile in generated})
            updated = CharacterRegistry(
                characters=tuple(updated_profiles[key] for key in sorted(updated_profiles))
            )
            _store_registry_in_settings(context, updated)
        else:
            updated = active_configured

        _write_plan(context, updated, generated=tuple(generated))
        return state.with_artifact(
            "character_reference",
            {
                "generated_count": len(generated),
                "character_ids": tuple(profile.character_id for profile in updated.characters),
                "generated_character_ids": tuple(profile.character_id for profile in generated),
                **lifecycle,
            },
        )


def _referenced_character_ids(state: PipelineState) -> tuple[str, ...]:
    ids: list[str] = []
    if state.assets is not None:
        for request in state.assets.requests:
            if request.kind not in {"image", "video"}:
                continue
            ids.extend(_metadata_character_ids(request.metadata))
    ids.extend(_artifact_character_ids(state.artifacts.get("character_appearances")))
    return tuple(dict.fromkeys(ids))


def _artifact_character_ids(artifact: object) -> tuple[str, ...]:
    if not isinstance(artifact, dict):
        return ()
    appearances = artifact.get("appearances")
    if not isinstance(appearances, (list, tuple)):
        return ()
    ids: list[str] = []
    for appearance in appearances:
        character_id = getattr(appearance, "character_id", None)
        if character_id is None and isinstance(appearance, dict):
            character_id = appearance.get("character_id")
        if isinstance(character_id, str) and character_id.strip():
            ids.append(character_id.strip())
    return tuple(ids)


def _metadata_character_ids(metadata: dict[str, Any]) -> tuple[str, ...]:
    raw = (
        metadata.get("visible_character_ids")
        if "visible_character_ids" in metadata
        else metadata.get("character_ids") or metadata.get("visible_characters") or ()
    )
    if isinstance(raw, str):
        raw = (raw,)
    if not isinstance(raw, (list, tuple)):
        return ()
    return tuple(str(value).strip() for value in raw if str(value).strip())


def _active_reference_registry(
    registry: CharacterRegistry,
    *,
    invalidate_legacy: bool = True,
) -> tuple[CharacterRegistry, dict[str, object]]:
    profiles = tuple(
        _active_reference_profile(profile, invalidate_legacy=invalidate_legacy)
        for profile in registry.characters
    )
    missing_counts = {
        profile.character_id: len(profile.reference_images) - len(active.reference_images)
        for profile, active in zip(registry.characters, profiles)
        if len(profile.reference_images) != len(active.reference_images)
    }
    return CharacterRegistry(characters=profiles), {
        "missing_generated_reference_count": sum(missing_counts.values()),
        "missing_generated_reference_character_ids": tuple(missing_counts),
    }


def _active_reference_profile(
    profile: CharacterProfile, *, invalidate_legacy: bool = True
) -> CharacterProfile:
    if profile.source != "generated_reference" or profile.status == "rejected":
        return profile
    fingerprinted = bool(profile.references) and all(
        reference.fingerprint for reference in profile.references
    )
    legacy_nested = any(_is_legacy_versioned_reference(path) for path in profile.reference_images)
    if invalidate_legacy and (not fingerprinted or legacy_nested):
        return replace(
            profile,
            status="stale",
            reference_images=(),
            references=tuple(
                replace(reference, status="stale") for reference in profile.references
            ),
            approved=False,
        )
    active = tuple(path for path in profile.reference_images if Path(path).is_file())
    if active == profile.reference_images:
        return profile
    status = "needs_reference" if profile.lock in {"high", "soft"} else "draft"
    return CharacterProfile(
        character_id=profile.character_id,
        scope=profile.scope,
        lock=profile.lock,
        status=status,
        aliases=profile.aliases,
        reference_images=active,
        reference_set_id=profile.reference_set_id,
        description=profile.description,
        traits=profile.traits,
        wardrobe=profile.wardrobe,
        age=profile.age,
        setting=profile.setting,
        approved=False,
        source=profile.source,
        version=profile.version,
        reference_count=profile.reference_count,
        reference_styles=profile.reference_styles,
        entity_type=profile.entity_type,
        identity_spec=profile.identity_spec,
        references=profile.references,
        profile_fingerprint=profile.profile_fingerprint,
    )


def _generate_reference(
    context: PipelineContext,
    profile: CharacterProfile,
    *,
    provider: AssetProvider,
) -> CharacterProfile:
    target_count = 1
    reference_index = 1
    prompt = _reference_prompt(
        profile,
        reference_index=reference_index,
        visual_identity=context.settings.get("visual_identity"),
    )
    fingerprint = _reference_fingerprint(
        context, profile, reference_index=reference_index, prompt=prompt, provider=provider
    )
    if profile.source == "generated_reference":
        legacy_identity_paths = tuple(
            item.path
            for item in profile.references
            if item.reference_type == "identity" and item.fingerprint == fingerprint
        )
    else:
        typed_identity_paths = tuple(
            item.path for item in profile.references if item.reference_type == "identity"
        )
        legacy_identity_paths = typed_identity_paths or profile.reference_images
    reusable_references = [
        path
        for path in legacy_identity_paths
        if Path(path).is_file() and not _is_legacy_versioned_reference(path)
    ]
    if reusable_references:
        reference_paths = [reusable_references[0]]
    else:
        request = AssetRequest(
            request_id=f"character-reference-{profile.character_id}",
            kind="image",
            prompt=prompt,
            required=True,
            metadata={
                "stage": "character_reference",
                "character_ids": (profile.character_id,),
                "continuity_lock": profile.lock,
                "reference_generation": True,
                "reference_index": reference_index,
                "reference_style": _reference_style(profile, reference_index),
                "reference_fingerprint": fingerprint,
            },
        )
        suffix = provider.output_suffix(request)
        output_path = context.cache.asset_artifact(
            "characters",
            f"{profile.character_id}/reference-{fingerprint[:12]}{suffix}",
        )
        if output_path.exists() and output_path.stat().st_size > 0:
            reference_path = output_path
        else:
            asset = provider.generate(request, output_path)
            reference_path = Path(asset.path)
            if not reference_path.is_absolute():
                reference_path = context.project.root / reference_path
        reference_paths = [reference_path.as_posix()]
    identity_references = tuple(
        CharacterReference(
            reference_id=f"{profile.character_id}-identity-{index:02d}",
            character_id=profile.character_id,
            path=path,
            reference_type="identity",
            fingerprint=_reference_fingerprint(
                context,
                profile,
                reference_index=index,
                prompt=_reference_prompt(
                    profile,
                    reference_index=index,
                    visual_identity=context.settings.get("visual_identity"),
                ),
                provider=provider,
            ),
            status="needs_review",
            provider=getattr(provider, "name", None),
            attempt=1,
        )
        for index, path in enumerate(reference_paths, start=1)
    )
    typed_references = identity_references
    return CharacterProfile(
        character_id=profile.character_id,
        scope=profile.scope,
        lock=profile.lock,
        status="needs_review",
        aliases=profile.aliases,
        reference_images=tuple(reference_paths),
        reference_set_id=profile.reference_set_id or f"{profile.character_id}-generated-reference",
        description=profile.description,
        traits=profile.traits,
        wardrobe=profile.wardrobe,
        age=profile.age,
        setting=profile.setting,
        approved=False,
        source="generated_reference",
        version=profile.version,
        reference_count=1,
        reference_styles=(DEFAULT_REFERENCE_STYLES[0],),
        entity_type=profile.entity_type,
        identity_spec=profile.identity_spec,
        references=typed_references,
        profile_fingerprint=profile.profile_fingerprint,
    )


def _has_required_reference_candidates(
    profile: CharacterProfile,
    *,
    context: PipelineContext,
    provider: AssetProvider,
) -> bool:
    if profile.source == "generated_reference":
        prompt = _reference_prompt(
            profile,
            reference_index=1,
            visual_identity=context.settings.get("visual_identity"),
        )
        expected_fingerprint = _reference_fingerprint(
            context,
            profile,
            reference_index=1,
            prompt=prompt,
            provider=provider,
        )
        identities = tuple(
            item
            for item in profile.references
            if item.reference_type == "identity"
            and item.fingerprint == expected_fingerprint
            and Path(item.path).is_file()
        )
        return bool(identities)
    if profile.references:
        identities = tuple(
            item
            for item in profile.references
            if item.reference_type == "identity" and Path(item.path).is_file()
        )
        return bool(identities)
    return any(Path(path).is_file() and not _is_legacy_versioned_reference(path) for path in profile.reference_images)


def _indexed_reference_paths(paths: tuple[str, ...]) -> dict[int, str]:
    indexed: dict[int, str] = {}
    for path in paths:
        item = Path(path)
        if not item.is_file():
            continue
        stem = item.stem
        if not stem.startswith("reference-"):
            continue
        raw_index = stem.removeprefix("reference-")
        if raw_index.isdigit():
            indexed[int(raw_index)] = path
    return indexed


def _reference_prompt(
    profile: CharacterProfile,
    *,
    reference_index: int,
    visual_identity: object | None = None,
) -> str:
    style = _reference_style(profile, reference_index)
    parts = [
        f"Character reference portrait for {profile.character_id}.",
        f"Reference angle/style: {style}.",
        _visual_identity_reference_prompt(visual_identity),
        _reference_style_instruction(style),
        profile.description,
        _identity_spec_prompt(profile),
        f"Traits: {', '.join(profile.traits)}." if profile.traits else None,
        f"Wardrobe: {profile.wardrobe}." if profile.wardrobe else None,
        f"Age: {profile.age}." if profile.age else None,
        f"Setting: {profile.setting}." if profile.setting else None,
        "Single consistent subject, neutral cinematic lighting, no readable text, no labels, no logos, no modern objects unless the character setting explicitly requires them.",
    ]
    return " ".join(part for part in parts if part)


def _visual_identity_reference_prompt(visual_identity: object | None) -> str:
    if not isinstance(visual_identity, dict):
        return _default_visual_identity_reference_prompt()
    art_direction = visual_identity.get("art_direction")
    channel_rules = visual_identity.get("channel_rules")
    lines: list[str] = []
    variant = visual_identity.get("variant")
    if isinstance(variant, str) and variant.strip():
        lines.append(f"Match channel visual identity variant: {variant.strip()}.")
    if isinstance(art_direction, dict):
        for key in ("medium", "character_style", "linework", "lighting", "palette"):
            value = art_direction.get(key)
            if isinstance(value, str) and value.strip():
                lines.append(f"Channel {key.replace('_', ' ')}: {value.strip()}")
    avoid: list[str] = []
    if isinstance(channel_rules, dict):
        raw_avoid = channel_rules.get("avoid")
        if isinstance(raw_avoid, (list, tuple)):
            avoid.extend(str(item).strip() for item in raw_avoid if str(item).strip())
    if avoid:
        lines.append("Avoid: " + ", ".join(dict.fromkeys(avoid)) + ".")
    lines.append(_default_visual_identity_reference_prompt())
    return " ".join(lines)


def _default_visual_identity_reference_prompt() -> str:
    return (
        "Render this as a 2D illustrated character identity reference that matches the channel style, "
        "not a photographic, photorealistic, live-action, glossy 3D, or synthetic-camera portrait. "
        "Use clean readable shapes, restrained painterly texture, and confident illustration linework while preserving exact identity facts."
    )


def _identity_spec_prompt(profile: CharacterProfile) -> str | None:
    spec = profile.identity_spec
    if spec is None:
        return None
    values = tuple(
        value
        for value in (
            spec.age_band,
            spec.presentation,
            spec.heritage,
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
    if not values:
        return None
    return (
        "Canonical identity facts: "
        + ", ".join(values)
        + ". These facts identify this person and must not be shared with another character."
    )


def _reference_fingerprint(
    context: PipelineContext,
    profile: CharacterProfile,
    *,
    reference_index: int,
    prompt: str,
    provider: AssetProvider,
) -> str:
    payload = {
        "schema": "character-reference-v3-single-identity",
        "character_id": profile.character_id,
        "profile_fingerprint": profile.profile_fingerprint,
        "version": profile.version,
        "reference_index": reference_index,
        "style": _reference_style(profile, reference_index),
        "prompt": prompt,
        "visual_identity": context.settings.get("visual_identity"),
        "provider": getattr(provider, "name", type(provider).__name__),
    }
    encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _reference_style_instruction(style: str) -> str:
    normalized = style.lower()
    if "2x2" in normalized and "sheet" in normalized:
        return (
            "Create one clean 2x2 face identity reference sheet with four large panels. The same character must appear in every panel; "
            "do not create four different people. Panel 1: front head-and-shoulders neutral face. Panel 2: three-quarter left "
            "head-and-shoulders neutral face. Panel 3: three-quarter right head-and-shoulders neutral face. Panel 4: side profile "
            "or slight profile head-and-shoulders neutral face. Keep all expressions neutral and focused, not sad, not happy, "
            "not smiling, and not dramatic. Show only face, hair, neck, hoodie/jacket collar, and upper shoulders. No hands, no props, "
            "no phone, no laptop, no papers, no activity poses, no labels, no readable text. Keep panels evenly spaced, plain neutral "
            "background, consistent outfit collar, consistent age, consistent hair, consistent facial structure, and very readable face detail."
        )
    if "face" in normalized and "sheet" in normalized:
        return (
            "Create one clean face identity sheet with large readable head-and-shoulders views of the same character. "
            "Prioritize facial structure, hair, age, and neutral identity; keep the outfit collar/shoulders consistent; no labels, no props, no hands."
        )
    if "full-body" in normalized or "wardrobe" in normalized:
        return (
            "Create one clean full-body wardrobe and silhouette reference of the same character. Use a neutral standing pose, "
            "plain background, no props, no labels, no readable text, and no emotional acting."
        )
    return (
        "Create one clean head-and-shoulders identity portrait of the same character. "
        "Neutral expression, plain background, readable face and hair, no props, no hands, no labels, no readable text, no scene action."
    )


def _reference_style(profile: CharacterProfile, reference_index: int) -> str:
    return DEFAULT_REFERENCE_STYLES[0]


def _is_legacy_versioned_reference(path: str) -> bool:
    return re.search(
        r"[/\\]cache[/\\]assets[/\\]characters[/\\][^/\\]+[/\\]v\d+[/\\]",
        path,
    ) is not None


def _store_registry_in_settings(context: PipelineContext, registry: CharacterRegistry) -> None:
    context.settings["characters"] = character_registry_to_config(registry)["characters"]


def _write_plan(
    context: PipelineContext,
    registry: CharacterRegistry,
    *,
    generated: tuple[CharacterProfile, ...],
) -> None:
    context.ensure_structure()
    context.manifests.write_json(
        context.cache.plan_artifact("character-reference-plan"),
        {
            "characters": registry.characters,
            "generated_character_ids": tuple(profile.character_id for profile in generated),
            "generated_count": len(generated),
        },
    )
