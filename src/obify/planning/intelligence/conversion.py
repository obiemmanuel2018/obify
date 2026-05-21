from __future__ import annotations

from pathlib import Path
from typing import Any

from obify.core.characters import (
    CharacterReference,
    CharacterRegistry,
    local_character_registry_path,
    write_character_registry,
)
from obify.planning.context import PlanningContext
from obify.planning.deterministic import _default_model, _default_provider, _defaults_from_config, _first_str
from obify.planning.intelligence.models import AssetDirection, IntelligenceResult
from obify.planning.intelligence.validation import (
    IntelligenceValidationError,
    validate_intelligence_result,
)
from obify.planning.models import PlannedAsset, ProductionPlan, ScenePlan


def production_plan_from_intelligence(
    context: PlanningContext,
    result: IntelligenceResult,
) -> ProductionPlan:
    issues = validate_intelligence_result(context, result)
    errors = [issue for issue in issues if issue.level == "error"]
    if errors:
        raise IntelligenceValidationError(errors)

    effective = context.project_config.effective_config
    defaults = _defaults_from_config(effective)
    title = _first_str(result.title, effective.get("title"), context.script.title, context.video_dir.name)
    slug = _first_str(result.slug, effective.get("slug"), context.video_dir.name)
    source_script = (
        context.script.path.resolve().relative_to(context.video_dir).as_posix()
        if context.script.path is not None
        else "script.md"
    )
    scene_by_id = {scene.id: scene for scene in result.scenes}
    scenes = tuple(
        _scene_plan(scene_by_id[script_scene.id], defaults)
        for script_scene in context.script.scenes
    )
    metadata = {
        "planner": result.metadata.planner,
        "planner_mode": "intelligent",
        "scene_count": len(scenes),
    }
    if result.metadata.provider:
        metadata["planner_provider"] = result.metadata.provider
    if result.metadata.model:
        metadata["planner_model"] = result.metadata.model
    if result.production_style:
        metadata["production_style"] = result.production_style
    return ProductionPlan(
        version=1,
        title=title,
        slug=slug,
        source_script=source_script,
        defaults=defaults,
        scenes=scenes,
        metadata=metadata,
    )


def write_character_registry_from_intelligence(
    context: PlanningContext,
    result: IntelligenceResult,
) -> Path | None:
    if not result.characters:
        return None
    registry = CharacterRegistry(
        version=1,
        characters=tuple(
            CharacterReference(
                id=character.id,
                name=character.name,
                description=character.description,
                prompt=character.reference_prompt,
                visual_traits=character.visual_traits,
                lock_strength=character.lock_strength,
                approved=False,
            )
            for character in result.characters
        ),
    )
    return write_character_registry(registry, local_character_registry_path(context.video_dir))


def _scene_plan(scene, defaults: dict[str, Any]) -> ScenePlan:
    voiceover = _asset(
        "voiceover",
        scene.id,
        scene.voiceover,
        defaults,
        output=f"assets/voiceover/{scene.id}.mp3",
        text=scene.voiceover.text,
    )
    still = None
    if scene.still:
        still = _asset(
            "still",
            scene.id,
            scene.still,
            defaults,
            output=f"assets/stills/{scene.id}.png",
            prompt=scene.still.prompt,
        )
    motion = None
    if scene.motion:
        motion = _asset(
            "motion",
            scene.id,
            scene.motion,
            defaults,
            output=f"assets/motion/{scene.id}.mp4",
            source=still.output if still else None,
            prompt=scene.motion.prompt,
            duration=scene.motion.duration or scene.duration,
        )
    music = None
    if scene.music:
        music = _asset(
            "music",
            scene.id,
            scene.music,
            defaults,
            output=f"assets/music/{scene.id}.mp3",
            prompt=scene.music.prompt,
            duration=scene.music.duration or scene.duration,
        )
    sfx = None
    if scene.sfx:
        sfx = _asset(
            "sfx",
            scene.id,
            scene.sfx,
            defaults,
            output=f"assets/sfx/{scene.id}.mp3",
            prompt=scene.sfx.prompt,
            duration=scene.sfx.duration or scene.duration,
        )
    return ScenePlan(
        id=scene.id,
        title=scene.title,
        duration=scene.duration,
        voiceover=voiceover,
        characters=scene.characters,
        still=still,
        motion=motion,
        music=music,
        sfx=sfx,
        notes=_join_notes(scene.notes, scene.continuity),
    )


def _asset(
    kind,
    scene_id: str,
    direction: AssetDirection,
    defaults: dict[str, Any],
    *,
    output: str,
    prompt: str | None = None,
    text: str | None = None,
    source: str | None = None,
    duration: str | None = None,
) -> PlannedAsset:
    default_key = "stills" if kind == "still" else kind
    return PlannedAsset(
        kind=kind,
        output=output,
        prompt=prompt,
        text=text,
        source=source,
        duration=duration,
        provider=direction.provider or _default_provider(defaults, default_key),
        model=direction.model or _default_model(defaults, default_key),
    )


def _join_notes(*values: str | None) -> str | None:
    parts = [value.strip() for value in values if value and value.strip()]
    return "\n\n".join(parts) if parts else None
