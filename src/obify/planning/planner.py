from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from obify.core.project import ProjectConfig, load_project_config
from obify.core.settings import PlanningSettings
from obify.planning.context import PlannerMode, PlanningContext
from obify.planning.director import enhance_directorial_quality
from obify.planning.models import (
    AudioMixPlan,
    AmbienceCuePlan,
    MusicArcPlan,
    PlannedAsset,
    PlannedVisualClip,
    ProductionPlan,
    ScenePlan,
    SfxCuePlan,
)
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
    content_mode = _first_str(effective.get("content_mode"), "documentary")
    title = _first_str(
        effective.get("title"),
        document.title,
        video_dir.name,
    )
    slug = _first_str(effective.get("slug"), video_dir.name)
    defaults = _defaults_from_config(effective)
    scenes = tuple(_scene_plan(scene, defaults) for scene in document.scenes)
    scenes = _with_channel_announcement_scene(scenes, document, project_config, defaults)
    music_arcs = tuple(_music_arc_plan(arc, defaults) for arc in document.music_arcs)
    sfx_cues = tuple(_sfx_cue_plan(cue, defaults) for cue in document.sfx_cues)
    ambience_cues = tuple(_ambience_cue_plan(cue, defaults) for cue in document.ambience_cues)
    source_script = (
        document.path.resolve().relative_to(video_dir).as_posix()
        if document.path is not None
        else "script.md"
    )
    plan = ProductionPlan(
        version=1,
        title=title,
        slug=slug,
        source_script=source_script,
        defaults=defaults,
        scenes=scenes,
        music_arcs=music_arcs,
        sfx_cues=sfx_cues,
        ambience_cues=ambience_cues,
        metadata={
            "planner": "obify script planner",
            "planner_mode": "script",
            "content_mode": content_mode,
            "scene_count": len(scenes),
            "music_arc_count": len(music_arcs),
            "sfx_cue_count": len(sfx_cues),
            "ambience_cue_count": len(ambience_cues),
        },
    )
    return enhance_directorial_quality(plan)


def _validate_script_for_planning(document) -> None:
    issues = validate_script(document)
    errors = [issue for issue in issues if issue.level == "error"]
    if errors:
        messages = "; ".join(issue.message for issue in errors)
        raise PlanningError(f"script is not ready for planning: {messages}")


def _scene_plan(scene, defaults: dict[str, Any]) -> ScenePlan:
    scene_id = _canonical_scene_id(scene.id)
    voiceover = None
    if scene.voiceover:
        voiceover = PlannedAsset(
            kind="voiceover",
            output=f"assets/voiceover/{scene_id}.mp3",
            text=scene.voiceover,
            tts_text=scene.voiceover_tts,
            voiceover_direction=scene.voiceover_direction,
            provider=_default_provider(defaults, "voiceover"),
            model=_default_model(defaults, "voiceover"),
        )
    visual_clips = _planned_visual_clips(scene, defaults)
    still = None
    if scene.visual and not visual_clips:
        still = PlannedAsset(
            kind="still",
            output=f"assets/stills/{scene_id}.png",
            prompt=scene.visual,
            provider=_default_provider(defaults, "stills"),
            model=_default_model(defaults, "stills"),
        )
    motion = None
    if scene.motion:
        source = still.output if still else None
        motion = PlannedAsset(
            kind="motion",
            output=f"assets/motion/{scene_id}.mp4",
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
            output=f"assets/music/{scene_id}.mp3",
            prompt=scene.music,
            duration=scene.duration,
            provider=_default_provider(defaults, "music"),
            model=_default_model(defaults, "music"),
            mix=_copy_mix(scene.music_mix),
        )
    sfx = None
    sfx_start_clip_id = None
    sfx_end_clip_id = None
    if scene.sfx:
        if visual_clips:
            sfx_start_clip_id = scene.sfx_start_clip_id or visual_clips[0].id
            sfx_end_clip_id = scene.sfx_end_clip_id or sfx_start_clip_id
        sfx = PlannedAsset(
            kind="sfx",
            output=f"assets/sfx/{scene_id}.mp3",
            prompt=scene.sfx,
            duration=scene.duration,
            provider=_default_provider(defaults, "sfx"),
            model=_default_model(defaults, "sfx"),
            mix=_copy_mix(scene.sfx_mix),
        )
    return ScenePlan(
        id=scene_id,
        title=scene.title,
        duration=scene.duration,
        voiceover=voiceover,
        visual_clips=visual_clips,
        characters=scene.characters or _characters_from_metadata(scene.metadata),
        still=still,
        visual_ken_burns=scene.visual_ken_burns,
        visual_fit=scene.visual_fit,
        transition_in=scene.transition_in,
        audio_intent=scene.audio_intent,
        motion=motion,
        music=music,
        sfx=sfx,
        sfx_start_clip_id=sfx_start_clip_id,
        sfx_end_clip_id=sfx_end_clip_id,
        metadata=scene.metadata,
    )


def _with_channel_announcement_scene(
    scenes: tuple[ScenePlan, ...],
    document: ScriptDocument,
    project_config: ProjectConfig,
    defaults: dict[str, Any],
) -> tuple[ScenePlan, ...]:
    if not scenes:
        return scenes
    announcement = _channel_announcement_config(project_config.effective_config)
    if not announcement:
        return scenes
    image_path = _announcement_image_manifest_path(
        announcement["ident_image_path"],
        video_dir=project_config.video_dir,
        channel_dir=project_config.channel_dir,
    )

    voiceover_text = _channel_announcement_voiceover(document, project_config)
    scene = ScenePlan(
        id="channel_announcement",
        title="Channel Announcement",
        duration=None,
        voiceover=PlannedAsset(
            kind="voiceover",
            output="assets/voiceover/channel_announcement.mp3",
            text=voiceover_text,
            provider=_default_provider(defaults, "voiceover"),
            model=_default_model(defaults, "voiceover"),
        ),
        still=PlannedAsset(
            kind="still",
            output=image_path,
            prompt=None,
            provider=None,
            model=None,
        ),
        visual_ken_burns="hold",
        visual_fit="cover",
        transition_in="dissolve",
    )
    return (scenes[0], scene, *scenes[1:])


def _channel_announcement_config(config: dict[str, Any]) -> dict[str, str] | None:
    opening = config.get("opening") or _defaults_from_config(config).get("opening")
    if not isinstance(opening, dict):
        return None
    raw = opening.get("channel_announcement")
    if not isinstance(raw, dict) or not bool(raw.get("enabled")):
        return None
    image_path = _optional_text(raw.get("ident_image_path"))
    if not image_path:
        raise PlanningError(
            "opening.channel_announcement.enabled requires ident_image_path"
        )
    return {"ident_image_path": image_path}


def _announcement_image_manifest_path(
    value: str,
    *,
    video_dir: Path,
    channel_dir: Path | None,
) -> str:
    path = Path(value.lstrip("/\\"))
    if not Path(value).is_absolute():
        candidates = [video_dir.resolve() / path]
        if channel_dir is not None:
            candidates.insert(0, channel_dir.resolve() / path)
        existing = next((candidate for candidate in candidates if candidate.exists()), candidates[0])
        return Path(os.path.relpath(existing.resolve(), video_dir.resolve())).as_posix()
    path = Path(value)
    resolved = path.resolve()
    allowed_roots = [video_dir.resolve()]
    if channel_dir is not None:
        allowed_roots.append(channel_dir.resolve())
    for root in allowed_roots:
        try:
            resolved.relative_to(root)
        except ValueError:
            continue
        return Path(os.path.relpath(resolved, video_dir.resolve())).as_posix()
    roots = ", ".join(str(root) for root in allowed_roots)
    raise PlanningError(
        "opening.channel_announcement.ident_image_path must point inside the "
        f"video or channel directory so it can be written safely to the manifest: {roots}"
    )


def _channel_announcement_voiceover(
    document: ScriptDocument,
    project_config: ProjectConfig,
) -> str:
    frontmatter = document.frontmatter.get("channel_announcement")
    if isinstance(frontmatter, dict):
        voiceover = _optional_text(frontmatter.get("voiceover"))
        if voiceover:
            return voiceover
    channel_name = _optional_text(project_config.effective_config.get("name")) or "this channel"
    title = _first_str(
        project_config.effective_config.get("title"),
        document.title,
        project_config.video_dir.name,
    )
    return f"This is {channel_name}. Today: {title}."


def _music_arc_plan(arc, defaults: dict[str, Any]) -> MusicArcPlan:
    return MusicArcPlan(
        id=arc.id,
        output=f"assets/music/{arc.id}.mp3",
        prompt=arc.prompt,
        start_scene_id=_canonical_scene_id(arc.start_scene_id),
        end_scene_id=_canonical_scene_id(arc.end_scene_id),
        purpose=arc.purpose,
        duck_under_voiceover=arc.duck_under_voiceover,
        provider=_default_provider(defaults, "music"),
        model=_default_model(defaults, "music"),
        mix=_copy_mix(arc.mix),
    )


def _sfx_cue_plan(cue, defaults: dict[str, Any]) -> SfxCuePlan:
    return SfxCuePlan(
        id=cue.id,
        output=f"assets/sfx/{cue.id}.mp3",
        prompt=cue.prompt,
        start_clip_id=_canonical_clip_id(cue.start_clip_id),
        end_clip_id=_canonical_clip_id(cue.end_clip_id) if cue.end_clip_id else None,
        prompt_influence=cue.prompt_influence,
        provider=_default_provider(defaults, "sfx"),
        model=_default_model(defaults, "sfx"),
        mix=_copy_mix(cue.mix),
    )


def _ambience_cue_plan(cue, defaults: dict[str, Any]) -> AmbienceCuePlan:
    return AmbienceCuePlan(
        id=cue.id,
        output=f"assets/sfx/{cue.id}.mp3",
        prompt=cue.prompt,
        start_scene_id=_canonical_scene_id(cue.start_scene_id),
        end_scene_id=_canonical_scene_id(cue.end_scene_id) if cue.end_scene_id else None,
        starts_before_scene_sec=cue.starts_before_scene_sec,
        ends_after_scene_sec=cue.ends_after_scene_sec,
        provider=_default_provider(defaults, "sfx"),
        model=_default_model(defaults, "sfx"),
        mix=_copy_mix(cue.mix),
    )


def _copy_mix(mix) -> AudioMixPlan | None:
    if mix is None:
        return None
    return AudioMixPlan(
        role=mix.role,
        base_gain_db=mix.base_gain_db,
        duck_under_voiceover=mix.duck_under_voiceover,
        ducked_gain_db=mix.ducked_gain_db,
        fade_in_sec=mix.fade_in_sec,
        fade_out_sec=mix.fade_out_sec,
        priority=mix.priority,
    )


def _planned_visual_clips(scene, defaults: dict[str, Any]) -> tuple[PlannedVisualClip, ...]:
    clips = list(scene.visual_clips)
    if not clips:
        return ()
    scene_id = _canonical_scene_id(scene.id)
    planned: list[PlannedVisualClip] = []
    for index, clip in enumerate(clips, start=1):
        clip_type = clip.type if hasattr(clip, "type") else clip["type"]
        prompt = clip.prompt if hasattr(clip, "prompt") else clip["prompt"]
        motion_prompt = clip.motion if hasattr(clip, "motion") else clip.get("motion")
        duration = clip.duration if hasattr(clip, "duration") else clip.get("duration")
        anchor = clip.anchor if hasattr(clip, "anchor") else clip.get("anchor")
        ken_burns = clip.ken_burns if hasattr(clip, "ken_burns") else clip.get("ken_burns")
        fit = clip.fit if hasattr(clip, "fit") else clip.get("fit")
        shot_type = clip.shot_type if hasattr(clip, "shot_type") else clip.get("shot_type")
        edit = clip.edit if hasattr(clip, "edit") else clip.get("edit")
        camera = clip.camera if hasattr(clip, "camera") else clip.get("camera")
        grade = clip.grade if hasattr(clip, "grade") else clip.get("grade")
        source_path = clip.source_path if hasattr(clip, "source_path") else clip.get("source_path")
        media_candidate_id = clip.media_candidate_id if hasattr(clip, "media_candidate_id") else clip.get("media_candidate_id")
        media_source_id = clip.media_source_id if hasattr(clip, "media_source_id") else clip.get("media_source_id")
        media_usage = clip.media_usage if hasattr(clip, "media_usage") else clip.get("media_usage")
        media_attribution = clip.media_attribution if hasattr(clip, "media_attribution") else clip.get("media_attribution")
        ideal_media_type = clip.ideal_media_type if hasattr(clip, "ideal_media_type") else clip.get("ideal_media_type")
        selection_reason = clip.selection_reason if hasattr(clip, "selection_reason") else clip.get("selection_reason")
        fallback_media_type = clip.fallback_media_type if hasattr(clip, "fallback_media_type") else clip.get("fallback_media_type")
        cost_priority = clip.cost_priority if hasattr(clip, "cost_priority") else clip.get("cost_priority")
        clip_id = clip.id if hasattr(clip, "id") else clip.get("id") or clip.get("clip_id")
        clip_id = _canonical_clip_id(clip_id) if clip_id else f"{scene_id}_clip_{index:02d}"
        if clip_type not in {"still", "motion", "video"}:
            raise PlanningError(
                f"scene {scene.id!r} uses unsupported visual clip type {clip_type!r}; "
                "supported visual clip types are 'still', 'motion', and 'video'"
            )
        output_stem = (
            f"assets/stills/{scene_id}.png"
            if len(clips) == 1 and clip_type == "still"
            else f"assets/stills/{scene_id}_clip_{index:02d}.png"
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
                output=f"assets/motion/{scene_id}_clip_{index:02d}.mp4",
                source=still_asset.output,
                prompt=motion_prompt,
                duration=duration,
                provider=_default_provider(defaults, "motion"),
                model=_default_model(defaults, "motion"),
            )
        if clip_type == "video":
            source_asset = None if source_path else still_asset
            asset = PlannedAsset(
                kind="video",
                output=source_path or f"assets/video/{scene_id}_clip_{index:02d}.mp4",
                source=None if source_path else still_asset.output,
                prompt=None if source_path else (motion_prompt or prompt),
                provider=None if source_path else _default_provider(defaults, "video"),
                model=None if source_path else _default_model(defaults, "video"),
            )
        planned.append(
            PlannedVisualClip(
                id=clip_id,
                type=clip_type,
                asset=asset,
                source_asset=source_asset,
                duration=duration,
                anchor=anchor,
                ken_burns=ken_burns,
                fit=fit,
                shot_type=shot_type,
                edit=edit if isinstance(edit, dict) else None,
                camera=camera if isinstance(camera, dict) else None,
                grade=grade if isinstance(grade, dict) else None,
                source_path=source_path,
                media_candidate_id=media_candidate_id,
                media_source_id=media_source_id,
                media_usage=media_usage,
                media_attribution=media_attribution,
                ideal_media_type=ideal_media_type,
                selection_reason=selection_reason,
                fallback_media_type=fallback_media_type,
                cost_priority=cost_priority,
            )
        )
    return tuple(planned)


def _canonical_scene_id(scene_id: str) -> str:
    import re

    match = re.fullmatch(r"(?:scene[-_]?)?s?(\d+)", scene_id.strip(), re.IGNORECASE)
    if match:
        return f"scene_{int(match.group(1)):02d}"
    return scene_id.strip().replace("-", "_")


def _canonical_clip_id(clip_id: str) -> str:
    import re

    match = re.fullmatch(r"((?:scene[-_]?)?s?\d+)[-_]clip[-_](\d+)", clip_id.strip(), re.IGNORECASE)
    if match:
        return f"{_canonical_scene_id(match.group(1))}_clip_{int(match.group(2)):02d}"
    return clip_id.strip().replace("-", "_")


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


def _optional_text(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None
