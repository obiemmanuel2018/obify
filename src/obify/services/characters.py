from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from obify.core.characters import (
    CharacterReference,
    CharacterRegistry,
    CharacterRegistryError,
    CharacterStatusReport,
    approve_character_reference as approve_character_reference_core,
    character_candidate_output,
    inspect_character_status,
    load_character_registry,
    local_character_registry_path,
    plan_character_registry,
)
from obify.core.settings import Settings
from obify.generation.providers import build_provider_registry
from obify.generation.references import CharacterReferenceBuildResult, build_character_references
from obify.generation.runner import RetryPolicy
from obify.services.projects import resolve_video_path


@dataclass(frozen=True)
class CharacterReferenceFile:
    character_id: str
    candidate_path: Path
    candidate_exists: bool
    approved_paths: tuple[str, ...]
    approved: bool


@dataclass(frozen=True)
class CharacterReferenceGenerationResult:
    video_dir: Path
    result: CharacterReferenceBuildResult


def plan_characters(project: Path, *, settings: Settings) -> CharacterRegistry:
    video_dir = resolve_video_path(project, settings)
    return plan_character_registry(video_dir)


def inspect_characters(project: Path, *, settings: Settings) -> CharacterStatusReport:
    video_dir = resolve_video_path(project, settings)
    return inspect_character_status(video_dir)


def list_character_references(
    project: Path,
    *,
    settings: Settings,
) -> tuple[CharacterReferenceFile, ...]:
    video_dir = resolve_video_path(project, settings)
    registry = load_character_registry(video_dir)
    items: list[CharacterReferenceFile] = []
    for character in registry.characters:
        candidate_path = character_candidate_output(video_dir, character.id)
        items.append(
            CharacterReferenceFile(
                character_id=character.id,
                candidate_path=candidate_path,
                candidate_exists=candidate_path.exists(),
                approved_paths=character.reference_images,
                approved=character.approved,
            )
        )
    return tuple(items)


def generate_character_references(
    project: Path,
    *,
    settings: Settings,
    provider_override: str | None = "fal",
    force: bool = False,
    dry_run: bool = False,
    confirm_paid_generation: bool = False,
) -> CharacterReferenceGenerationResult:
    if not dry_run and not confirm_paid_generation:
        raise PermissionError(
            "character reference generation can call paid providers; pass "
            "confirm_paid_generation=True to continue"
        )
    video_dir = resolve_video_path(project, settings)
    providers = _provider_registry(settings, provider_override=provider_override)
    retry = settings.generation.retry
    result = build_character_references(
        video_dir,
        force=force,
        dry_run=dry_run,
        providers=providers,
        provider_override=provider_override,
        retry_policy=RetryPolicy(
            max_attempts=retry.max_attempts,
            initial_delay_sec=retry.initial_delay_sec,
            backoff_factor=retry.backoff_factor,
        ),
    )
    return CharacterReferenceGenerationResult(video_dir=video_dir, result=result)


def approve_character_reference(
    project: Path,
    character_id: str,
    *,
    settings: Settings,
    candidate_path: Path | None = None,
    force: bool = False,
) -> CharacterReference:
    video_dir = resolve_video_path(project, settings)
    registry = load_character_registry(video_dir)
    existing = registry.by_id().get(character_id)
    if existing is None:
        raise CharacterRegistryError(f"unknown character: {character_id}")
    if existing.approved and not force:
        raise CharacterRegistryError(
            f"character already approved: {character_id}; pass force=True to replace it"
        )
    if candidate_path is not None and not candidate_path.is_absolute():
        candidate_path = video_dir / candidate_path
    return approve_character_reference_core(
        video_dir,
        character_id,
        candidate_path=candidate_path,
    )


def character_registry_path(project: Path, *, settings: Settings) -> Path:
    return local_character_registry_path(resolve_video_path(project, settings))


def _provider_registry(settings: Settings, *, provider_override: str | None):
    return build_provider_registry(
        settings,
        include_fake=provider_override == "fake",
        include_elevenlabs=provider_override in {None, "elevenlabs"},
        include_elevenlabs_music=provider_override in {None, "elevenlabs_music"},
        include_elevenlabs_sfx=provider_override in {None, "elevenlabs_sfx"},
        include_fal=provider_override in {None, "fal"},
    )
