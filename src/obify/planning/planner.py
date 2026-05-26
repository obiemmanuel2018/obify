from __future__ import annotations

from pathlib import Path
from typing import Any

from obify.core.project import ProjectConfig, load_project_config
from obify.core.settings import PlanningSettings
from obify.planning.context import PlannerMode, PlanningContext
from obify.planning.models import MusicArcPlan, PlannedAsset, PlannedVisualClip, ProductionPlan, ScenePlan
from obify.planning.script import ScriptDocument, parse_script_file, validate_script


class PlanningError(ValueError):
    pass

def build_production_plan(
    video_dir: Path,
    *,
    planner: PlannerMode | str = "script",
    planning_settings: PlanningSettings | None = None,
) -> ProductionPlan:
    _ = planner, planning_settings
    video_dir = Path(video_dir).resolve()
    context = build_planning_context(video_dir)
    return plan_from_script(context.script, context.project_config)


def build_planning_context(video_dir: Path) -> PlanningContext:
    video_dir = Path(video_dir).resolve()
    document = parse_script_file(video_dir / "script.md")
    _validate_script_for_planning(document)
    project_config = load_project_config(video_dir)
    return PlanningContext(
        video_dir=video_dir,
        script=document,
        project_config=project_config,
    )


def plan_from_script(
    document: ScriptDocument,
    project_config: ProjectConfig,
) -> ProductionPlan:
    video_dir = project_config.video_dir
    effective = project_config.effective_config
    title = _first_str(
        effective.get("title"),
        document.title,
        video_dir.name,
    )
    slug = _first_str(effective.get("slug"), video_dir.name)
    defaults = _defaults_from_config(effective)
    scenes = tuple(_scene_plan(scene, defaults) for scene in document.scenes)
    music_arcs = tuple(_music_arc_plan(arc, defaults) for arc in document.music_arcs)
    source_script = (
        document.path.resolve().relative_to(video_dir).as_posix()
        if document.path is not None
        else "script.md"
    )
    return ProductionPlan(
        version=1,
        title=title,
        slug=slug,
        source_script=source_script,
        defaults=defaults,
        scenes=scenes,
        music_arcs=music_arcs,
        metadata={
            "planner": "obify script planner",
            "planner_mode": "script",
            "scene_count": len(scenes),
            "music_arc_count": len(music_arcs),
        },
    )


def _validate_script_for_planning(document) -> None:
    issues = validate_script(document)
    errors = [issue for issue in issues if issue.level == "error"]
    if errors:
        messages = "; ".join(issue.message for issue in errors)
        raise PlanningError(f"script is not ready for planning: {messages}")


def _scene_plan(scene, defaults: dict[str, Any]) -> ScenePlan:
    voiceover = None
    if scene.voiceover:
        voiceover = PlannedAsset(
            kind="voiceover",
            output=f"assets/voiceover/{scene.id}.mp3",
            text=scene.voiceover,
            voiceover_direction=scene.voiceover_direction,
            provider=_default_provider(defaults, "voiceover"),
            model=_default_model(defaults, "voiceover"),
        )
    visual_clips = _planned_visual_clips(scene, defaults)
    still = None
    if scene.visual and not visual_clips:
        still = PlannedAsset(
            kind="still",
            output=f"assets/stills/{scene.id}.png",
            prompt=scene.visual,
            provider=_default_provider(defaults, "stills"),
            model=_default_model(defaults, "stills"),
        )
    motion = None
    if scene.motion:
        source = still.output if still else None
        motion = PlannedAsset(
            kind="motion",
            output=f"assets/motion/{scene.id}.mp4",
            source=source,
            prompt=scene.motion,
            duration=scene.duration,
            provider=_default_provider(defaults, "motion"),
            model=_default_model(defaults, "motion"),
        )
    music = None
    if scene.music:
        music = PlannedAsset(
            kind="music",
            output=f"assets/music/{scene.id}.mp3",
            prompt=scene.music,
            duration=scene.duration,
            provider=_default_provider(defaults, "music"),
            model=_default_model(defaults, "music"),
        )
    sfx = None
    if scene.sfx:
        sfx = PlannedAsset(
            kind="sfx",
            output=f"assets/sfx/{scene.id}.mp3",
            prompt=scene.sfx,
            duration=scene.duration,
            provider=_default_provider(defaults, "sfx"),
            model=_default_model(defaults, "sfx"),
        )
    return ScenePlan(
        id=scene.id,
        title=scene.title,
        duration=scene.duration,
        voiceover=voiceover,
        visual_clips=visual_clips,
        characters=scene.characters or _characters_from_metadata(scene.metadata),
        still=still,
        visual_ken_burns=scene.visual_ken_burns,
        visual_fit=scene.visual_fit,
        transition_in=scene.transition_in,
        motion=motion,
        music=music,
        sfx=sfx,
    )


def _music_arc_plan(arc, defaults: dict[str, Any]) -> MusicArcPlan:
    return MusicArcPlan(
        id=arc.id,
        output=f"assets/music/{arc.id}.mp3",
        prompt=arc.prompt,
        start_scene_id=arc.start_scene_id,
        end_scene_id=arc.end_scene_id,
        purpose=arc.purpose,
        duck_under_voiceover=arc.duck_under_voiceover,
        provider=_default_provider(defaults, "music"),
        model=_default_model(defaults, "music"),
    )


def _planned_visual_clips(scene, defaults: dict[str, Any]) -> tuple[PlannedVisualClip, ...]:
    clips = list(scene.visual_clips)
    if not clips:
        return ()
    planned: list[PlannedVisualClip] = []
    for index, clip in enumerate(clips, start=1):
        clip_type = clip.type if hasattr(clip, "type") else clip["type"]
        prompt = clip.prompt if hasattr(clip, "prompt") else clip["prompt"]
        motion_prompt = clip.motion if hasattr(clip, "motion") else clip.get("motion")
        duration = clip.duration if hasattr(clip, "duration") else clip.get("duration")
        anchor = clip.anchor if hasattr(clip, "anchor") else clip.get("anchor")
        ken_burns = clip.ken_burns if hasattr(clip, "ken_burns") else clip.get("ken_burns")
        fit = clip.fit if hasattr(clip, "fit") else clip.get("fit")
        if clip_type not in {"still", "motion"}:
            raise PlanningError(
                f"scene {scene.id!r} uses unsupported visual clip type {clip_type!r}; "
                "supported visual clip types are 'still' and 'motion'"
            )
        output_stem = (
            f"assets/stills/{scene.id}.png"
            if len(clips) == 1 and clip_type == "still"
            else f"assets/stills/{scene.id}-clip-{index:02d}.png"
        )
        still_asset = PlannedAsset(
            kind="still",
            output=output_stem,
            prompt=prompt,
            provider=_default_provider(defaults, "stills"),
            model=_default_model(defaults, "stills"),
        )
        asset = still_asset
        source_asset = None
        if clip_type == "motion":
            source_asset = still_asset
            asset = PlannedAsset(
                kind="motion",
                output=f"assets/motion/{scene.id}-clip-{index:02d}.mp4",
                source=still_asset.output,
                prompt=motion_prompt,
                duration=duration or scene.duration,
                provider=_default_provider(defaults, "motion"),
                model=_default_model(defaults, "motion"),
            )
        planned.append(
            PlannedVisualClip(
                type=clip_type,
                asset=asset,
                source_asset=source_asset,
                duration=duration,
                anchor=anchor,
                ken_burns=ken_burns,
                fit=fit,
            )
        )
    return tuple(planned)


def _defaults_from_config(config: dict[str, Any]) -> dict[str, Any]:
    defaults = config.get("defaults") or {}
    if not isinstance(defaults, dict):
        return {}
    return defaults


def _default_provider(defaults: dict[str, Any], asset_key: str) -> str | None:
    spec = _generation_default(defaults, asset_key)
    value = spec.get("provider")
    return value if isinstance(value, str) and value else None


def _default_model(defaults: dict[str, Any], asset_key: str) -> str | None:
    spec = _generation_default(defaults, asset_key)
    value = spec.get("model")
    return value if isinstance(value, str) and value else None


def _generation_default(defaults: dict[str, Any], asset_key: str) -> dict[str, Any]:
    generation = defaults.get("generation") or {}
    if not isinstance(generation, dict):
        return {}
    generation_defaults = generation.get("defaults") or {}
    if not isinstance(generation_defaults, dict):
        return {}
    spec = generation_defaults.get(asset_key) or {}
    return spec if isinstance(spec, dict) else {}


def _characters_from_metadata(metadata: dict[str, Any]) -> tuple[str, ...]:
    value = metadata.get("characters")
    if isinstance(value, str):
        return tuple(part.strip() for part in value.split(",") if part.strip())
    if isinstance(value, list):
        return tuple(item.strip() for item in value if isinstance(item, str) and item.strip())
    return ()


def _first_str(*values: object) -> str:
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return "Untitled"
