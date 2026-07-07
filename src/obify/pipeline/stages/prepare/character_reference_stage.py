from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from obify.characters import load_character_registry
from obify.domain import AssetRequest, CharacterProfile, CharacterRegistry
from obify.pipeline.context import PipelineContext
from obify.pipeline.stages.prepare.asset_stage import AssetProvider, PlaceholderAssetProvider
from obify.pipeline.state import PipelineState


@dataclass(frozen=True)
class CharacterReferenceStage:
    """Create missing character reference images before visual generation."""

    provider: AssetProvider = PlaceholderAssetProvider()
    name: str = "character_reference"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.assets is None or not state.assets.requests:
            return state

        configured = load_character_registry(context.project.root, context.settings.get("characters"))
        referenced_ids = _referenced_character_ids(state)
        if not referenced_ids:
            _write_plan(context, configured, generated=())
            return state.with_artifact("character_reference", {"generated_count": 0, "character_ids": ()})

        profiles_by_id = {profile.character_id: profile for profile in configured.characters}
        generated: list[CharacterProfile] = []
        for character_id in referenced_ids:
            profile = profiles_by_id.get(character_id)
            if profile is None or len(profile.reference_images) >= profile.reference_count:
                continue
            generated.append(_generate_reference(context, profile, provider=self.provider))

        if generated:
            updated_profiles = {
                profile.character_id: profile
                for profile in configured.characters
            }
            updated_profiles.update({profile.character_id: profile for profile in generated})
            updated = CharacterRegistry(characters=tuple(updated_profiles[key] for key in sorted(updated_profiles)))
            _store_registry_in_settings(context, updated)
        else:
            updated = configured

        _write_plan(context, updated, generated=tuple(generated))
        return state.with_artifact(
            "character_reference",
            {
                "generated_count": len(generated),
                "character_ids": tuple(profile.character_id for profile in updated.characters),
                "generated_character_ids": tuple(profile.character_id for profile in generated),
            },
        )


def _referenced_character_ids(state: PipelineState) -> tuple[str, ...]:
    ids: list[str] = []
    if state.assets is not None:
        for request in state.assets.requests:
            if request.kind not in {"image", "video"}:
                continue
            ids.extend(_metadata_character_ids(request.metadata))
    return tuple(dict.fromkeys(ids))


def _metadata_character_ids(metadata: dict[str, Any]) -> tuple[str, ...]:
    raw = metadata.get("character_ids") or metadata.get("visible_characters") or ()
    if isinstance(raw, str):
        raw = (raw,)
    if not isinstance(raw, (list, tuple)):
        return ()
    return tuple(str(value).strip() for value in raw if str(value).strip())


def _generate_reference(context: PipelineContext, profile: CharacterProfile, *, provider: AssetProvider) -> CharacterProfile:
    reference_paths = list(profile.reference_images)
    target_count = max(1, profile.reference_count)
    for reference_index in range(len(reference_paths) + 1, target_count + 1):
        request = AssetRequest(
            request_id=f"character-reference-{profile.character_id}-{reference_index:02d}",
            kind="image",
            prompt=_reference_prompt(profile, reference_index=reference_index),
            required=True,
            metadata={
                "stage": "character_reference",
                "character_ids": (profile.character_id,),
                "continuity_lock": profile.lock,
                "reference_generation": True,
                "reference_index": reference_index,
                "reference_style": _reference_style(profile, reference_index),
            },
        )
        suffix = provider.output_suffix(request)
        output_path = context.cache.asset_artifact(
            "characters",
            f"{profile.character_id}-reference-{reference_index:02d}{suffix}",
        )
        if output_path.exists() and output_path.stat().st_size > 0:
            reference_path = output_path
        else:
            asset = provider.generate(request, output_path)
            reference_path = Path(asset.path)
            if not reference_path.is_absolute():
                reference_path = context.project.root / reference_path
        reference_paths.append(reference_path.as_posix())
    return CharacterProfile(
        character_id=profile.character_id,
        lock=profile.lock,
        reference_images=tuple(reference_paths),
        reference_set_id=profile.reference_set_id or f"{profile.character_id}-generated-reference",
        description=profile.description,
        traits=profile.traits,
        wardrobe=profile.wardrobe,
        age=profile.age,
        setting=profile.setting,
        approved=True,
        source="generated_reference",
        reference_count=target_count,
        reference_styles=profile.reference_styles,
    )


def _reference_prompt(profile: CharacterProfile, *, reference_index: int) -> str:
    style = _reference_style(profile, reference_index)
    parts = [
        f"Character reference portrait for {profile.character_id}.",
        f"Reference angle/style: {style}.",
        profile.description,
        f"Traits: {', '.join(profile.traits)}." if profile.traits else None,
        f"Wardrobe: {profile.wardrobe}." if profile.wardrobe else None,
        f"Age: {profile.age}." if profile.age else None,
        f"Setting: {profile.setting}." if profile.setting else None,
        "Single consistent subject, neutral cinematic lighting, no readable text, no modern objects.",
    ]
    return " ".join(part for part in parts if part)


def _reference_style(profile: CharacterProfile, reference_index: int) -> str:
    if profile.reference_styles:
        return profile.reference_styles[(reference_index - 1) % len(profile.reference_styles)]
    defaults = ("front portrait", "three-quarter portrait", "full body costume reference")
    return defaults[(reference_index - 1) % len(defaults)]


def _store_registry_in_settings(context: PipelineContext, registry: CharacterRegistry) -> None:
    context.settings["characters"] = {
        "characters": {
            profile.character_id: {
                "lock": profile.lock,
                "reference_images": profile.reference_images,
                "reference_set_id": profile.reference_set_id,
                "description": profile.description,
                "traits": profile.traits,
                "wardrobe": profile.wardrobe,
                "age": profile.age,
                "setting": profile.setting,
                "approved": profile.approved,
                "source": profile.source,
                "reference_count": profile.reference_count,
                "reference_styles": profile.reference_styles,
            }
            for profile in registry.characters
        }
    }


def _write_plan(context: PipelineContext, registry: CharacterRegistry, *, generated: tuple[CharacterProfile, ...]) -> None:
    context.ensure_structure()
    context.manifests.write_json(
        context.cache.plan_artifact("character-reference-plan"),
        {
            "characters": registry.characters,
            "generated_character_ids": tuple(profile.character_id for profile in generated),
            "generated_count": len(generated),
        },
    )
