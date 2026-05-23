from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from obify.planning.development.models import (
    CharacterDesign,
    DevelopedScene,
    DevelopedScript,
    ProductionPriority,
    StoryDevelopmentRequest,
)


class ProductionPriorityOutput(BaseModel):
    motion: int = Field(default=0, ge=0, le=10)
    music: int = Field(default=0, ge=0, le=10)
    sfx: int = Field(default=0, ge=0, le=10)
    reason: str | None = None


class DevelopedSceneOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    duration: str | None = None
    characters: list[str] = Field(default_factory=list)
    voiceover: str
    voiceover_direction: str | None = None
    visual: str
    motion: str | None = None
    music: str | None = None
    sfx: str | None = None
    production_priority: ProductionPriorityOutput = Field(
        default_factory=ProductionPriorityOutput
    )
    notes: str | None = None


class CharacterDesignOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str | None = None
    description: str | None = None
    prompt: str | None = None
    visual_traits: dict[str, Any] = Field(default_factory=dict)
    lock_strength: str = "high"


class DevelopedScriptOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    frontmatter: dict[str, Any] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)
    development_brief: dict[str, Any] = Field(default_factory=dict)
    creative_treatment: dict[str, Any] = Field(default_factory=dict)
    characters: list[CharacterDesignOutput] = Field(default_factory=list)
    quality_check: dict[str, Any] = Field(default_factory=dict)
    scenes: list[DevelopedSceneOutput]


def developed_script_output_schema() -> dict[str, Any]:
    return DevelopedScriptOutput.model_json_schema()


def developed_script_from_output(
    output: DevelopedScriptOutput | dict[str, Any],
    *,
    request: StoryDevelopmentRequest,
    provider: str,
    model: str,
) -> DevelopedScript:
    parsed = output if isinstance(output, DevelopedScriptOutput) else DevelopedScriptOutput.model_validate(output)
    title = parsed.title or request.title or request.path.stem.replace("-", " ").title()
    frontmatter = {
        **request.frontmatter,
        **parsed.frontmatter,
        "title": title,
        "source": request.path.name,
        "development_stage": "draft",
        "development_method": "intelligent",
        "development_provider": provider,
        "development_model": model,
        "generated_by": f"{provider}:{model}",
    }
    scenes = tuple(
        DevelopedScene(
            id=scene.id,
            title=scene.title,
            voiceover=scene.voiceover,
            visual=scene.visual,
            voiceover_direction=scene.voiceover_direction,
            motion=scene.motion,
            music=scene.music,
            sfx=scene.sfx,
            characters=tuple(scene.characters),
            duration=scene.duration,
            notes=scene.notes,
            production_priority=ProductionPriority(
                motion=scene.production_priority.motion,
                music=scene.production_priority.music,
                sfx=scene.production_priority.sfx,
                reason=scene.production_priority.reason,
            ),
        )
        for scene in parsed.scenes
    )
    return DevelopedScript(
        title=title,
        scenes=scenes,
        frontmatter=frontmatter,
        notes=tuple(parsed.notes)
        or ("Review scene pacing, character locks, music, and SFX before generation.",),
        development_brief=parsed.development_brief,
        creative_treatment=parsed.creative_treatment,
        characters=tuple(
            CharacterDesign(
                id=character.id,
                name=character.name,
                description=character.description,
                prompt=character.prompt,
                visual_traits=character.visual_traits,
                lock_strength=character.lock_strength,
            )
            for character in parsed.characters
        ),
        quality_check=parsed.quality_check,
    )
