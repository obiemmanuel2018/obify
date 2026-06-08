from __future__ import annotations

from dataclasses import replace
import re

from obify.core.settings import PlanningSettings
from obify.planning.development.models import DevelopedScene, DevelopedScript, MusicArc, SfxCue, VisualClip


def normalize_developed_script_budgets(
    script: DevelopedScript,
    *,
    settings: PlanningSettings,
) -> DevelopedScript:
    """Prune optional agent fields that exceed media limits.

    The prompt asks the model to rank every scene with production_priority.
    This defensive pass uses that ranking when the model still overproduces.
    """
    budgets = settings.development.budgets
    scenes = list(script.scenes)
    scenes = _prune_motion_budget(scenes, budgets.motion_scenes.mode, budgets.motion_scenes.count)
    scenes = _prune_video_budget(
        scenes,
        settings.development.visual_strategy.video.mode,
        settings.development.visual_strategy.video.target_per_episode,
    )
    scenes = _prune_visual_clip_budget(
        scenes,
        budgets.still_clips_per_scene.mode,
        budgets.still_clips_per_scene.count,
    )
    scenes = _prune_max_budget(scenes, "music", budgets.music_tracks.mode, budgets.music_tracks.count)
    scenes = _prune_max_budget(scenes, "sfx", budgets.sfx_cues.mode, budgets.sfx_cues.count)
    music_arcs = _prune_music_arcs(script.music_arcs, budgets.music_tracks.mode, budgets.music_tracks.count)
    sfx_cues = _retarget_sfx_cues(script.sfx_cues, scenes)
    if tuple(scenes) == script.scenes and music_arcs == script.music_arcs and sfx_cues == script.sfx_cues:
        return script
    return replace(script, scenes=tuple(scenes), music_arcs=music_arcs, sfx_cues=sfx_cues)


def _prune_max_budget(
    scenes: list[DevelopedScene],
    field: str,
    mode: str,
    count: int,
) -> list[DevelopedScene]:
    if mode != "max":
        return scenes
    if count < 0:
        return scenes

    candidate_indexes = [
        index for index, scene in enumerate(scenes) if _has_value(getattr(scene, field))
    ]
    if len(candidate_indexes) <= count:
        return scenes

    keep_indexes = set(
        sorted(
            candidate_indexes,
            key=lambda index: _cue_priority(scenes[index], field, index),
            reverse=True,
        )[:count]
    )
    normalized: list[DevelopedScene] = []
    for index, scene in enumerate(scenes):
        if index in keep_indexes or not _has_value(getattr(scene, field)):
            normalized.append(scene)
            continue
        normalized.append(replace(scene, **{field: None}))
    return normalized


def _prune_motion_budget(
    scenes: list[DevelopedScene],
    mode: str,
    count: int,
) -> list[DevelopedScene]:
    if mode != "max" or count < 0:
        return scenes
    candidates = _motion_candidates(scenes)
    if len(candidates) <= count:
        return scenes
    keep = set(
        sorted(
            candidates,
            key=lambda candidate: _motion_candidate_priority(scenes[candidate[0]], candidate),
            reverse=True,
        )[:count]
    )
    normalized: list[DevelopedScene] = []
    for scene_index, scene in enumerate(scenes):
        scene_motion = scene.motion if (scene_index, "scene", None) in keep else None
        kept_clips: list[VisualClip] = []
        pruned_motion_clips: list[VisualClip] = []
        for clip_index, clip in enumerate(scene.visual_clips):
            should_prune = (
                clip.type.strip().lower() == "motion"
                and (scene_index, "clip", clip_index) not in keep
            )
            if should_prune:
                pruned_motion_clips.append(clip)
            else:
                kept_clips.append(clip)
        visual_clips = tuple(kept_clips)
        if not visual_clips and not _has_value(scene.visual) and pruned_motion_clips:
            visual_clips = (_motion_clip_as_still(pruned_motion_clips[0]),)
        if scene_motion == scene.motion and visual_clips == scene.visual_clips:
            normalized.append(scene)
            continue
        normalized.append(
            replace(
                scene,
                motion=scene_motion,
                visual_clips=visual_clips,
            )
        )
    return normalized


def _prune_video_budget(
    scenes: list[DevelopedScene],
    mode: str,
    count: int | None,
) -> list[DevelopedScene]:
    if mode == "unlimited" or count is None:
        return scenes
    max_count = 0 if mode == "off" else count
    if max_count < 0:
        return scenes
    candidates = _clip_type_candidates(scenes, "video")
    if len(candidates) <= max_count:
        return scenes
    keep = set(
        sorted(
            candidates,
            key=lambda candidate: _visual_clip_candidate_priority(scenes[candidate[0]], candidate, "video"),
            reverse=True,
        )[:max_count]
    )
    normalized: list[DevelopedScene] = []
    for scene_index, scene in enumerate(scenes):
        visual_clips: list[VisualClip] = []
        changed = False
        for clip_index, clip in enumerate(scene.visual_clips):
            if clip.type.strip().lower() == "video" and (scene_index, clip_index) not in keep:
                visual_clips.append(_motion_clip_as_still(clip))
                changed = True
            else:
                visual_clips.append(clip)
        if not changed:
            normalized.append(scene)
            continue
        normalized.append(replace(scene, visual_clips=tuple(visual_clips)))
    return normalized


def _prune_visual_clip_budget(
    scenes: list[DevelopedScene],
    mode: str,
    count: int,
) -> list[DevelopedScene]:
    if mode != "max" or count < 0:
        return scenes
    normalized: list[DevelopedScene] = []
    for scene in scenes:
        if len(scene.visual_clips) <= count:
            normalized.append(scene)
            continue
        kept_clips = scene.visual_clips[:count]
        normalized.append(
            replace(
                scene,
                visual_clips=kept_clips,
                sfx_start_clip_id=_retarget_clip_ref(scene.sfx_start_clip_id, scene, kept_clips),
                sfx_end_clip_id=_retarget_clip_ref(scene.sfx_end_clip_id, scene, kept_clips),
            )
        )
    return normalized


def _motion_clip_as_still(clip: VisualClip) -> VisualClip:
    original_type = clip.type.strip().lower() or "motion"
    return replace(
        clip,
        type="still",
        motion=None,
        fit="cover",
        ken_burns=clip.ken_burns or "slow_zoom_in",
        ideal_media_type=clip.ideal_media_type or original_type,
        fallback_media_type=clip.fallback_media_type or "still",
        selection_reason=clip.selection_reason or "Downgraded to still by media budget normalization.",
        source_path=None if original_type == "video" else clip.source_path,
    )


def _cue_priority(scene: DevelopedScene, field: str, index: int) -> tuple[int, int]:
    score = getattr(scene.production_priority, field)
    return (score, -index)


def _clip_priority_score(clip: VisualClip) -> int:
    priorities = {"high": 2, "medium": 1, "low": 0}
    priority = priorities.get((clip.priority or "").strip().lower(), 1)
    cost_priority = priorities.get((clip.cost_priority or "").strip().lower(), 1)
    return max(priority, cost_priority)


def _motion_candidates(
    scenes: list[DevelopedScene],
) -> list[tuple[int, str, int | None]]:
    candidates: list[tuple[int, str, int | None]] = []
    for scene_index, scene in enumerate(scenes):
        if _has_value(scene.motion):
            candidates.append((scene_index, "scene", None))
        for clip_index, clip in enumerate(scene.visual_clips):
            if clip.type.strip().lower() == "motion":
                candidates.append((scene_index, "clip", clip_index))
    return candidates


def _motion_candidate_priority(
    scene: DevelopedScene,
    candidate: tuple[int, str, int | None],
) -> tuple[int, int, int, int]:
    scene_index, candidate_kind, clip_index = candidate
    kind_rank = 1 if candidate_kind == "scene" else 0
    clip_rank = -(clip_index or 0)
    clip_priority = (
        _clip_priority_score(scene.visual_clips[clip_index])
        if candidate_kind == "clip" and clip_index is not None
        else 1
    )
    return (scene.production_priority.motion, clip_priority, kind_rank, -scene_index + clip_rank)


def _clip_type_candidates(
    scenes: list[DevelopedScene],
    clip_type: str,
) -> list[tuple[int, int]]:
    candidates: list[tuple[int, int]] = []
    for scene_index, scene in enumerate(scenes):
        for clip_index, clip in enumerate(scene.visual_clips):
            if clip.type.strip().lower() == clip_type:
                candidates.append((scene_index, clip_index))
    return candidates


def _visual_clip_candidate_priority(
    scene: DevelopedScene,
    candidate: tuple[int, int],
    field: str,
) -> tuple[int, int, int]:
    scene_index, clip_index = candidate
    clip = scene.visual_clips[clip_index]
    return (getattr(scene.production_priority, field), _clip_priority_score(clip), -scene_index - clip_index)


def _has_value(value: str | None) -> bool:
    return bool(value and value.strip())


def _prune_music_arcs(
    music_arcs: tuple[MusicArc, ...],
    mode: str,
    count: int,
) -> tuple[MusicArc, ...]:
    if mode != "max" or count < 0 or len(music_arcs) <= count:
        return music_arcs
    return music_arcs[:count]


def _retarget_sfx_cues(
    cues: tuple[SfxCue, ...],
    scenes: list[DevelopedScene],
) -> tuple[SfxCue, ...]:
    if not cues:
        return cues
    by_scene = {scene.id: scene for scene in scenes}
    retargeted: list[SfxCue] = []
    for cue in cues:
        start_clip_id = _retarget_clip_ref_for_scenes(cue.start_clip_id, by_scene)
        end_clip_id = _retarget_clip_ref_for_scenes(cue.end_clip_id, by_scene)
        if start_clip_id == cue.start_clip_id and end_clip_id == cue.end_clip_id:
            retargeted.append(cue)
            continue
        retargeted.append(replace(cue, start_clip_id=start_clip_id, end_clip_id=end_clip_id))
    return tuple(retargeted)


def _retarget_clip_ref_for_scenes(
    clip_id: str | None,
    scenes: dict[str, DevelopedScene],
) -> str | None:
    scene_id = _scene_id_from_clip_ref(clip_id)
    if scene_id is None:
        return clip_id
    scene = scenes.get(scene_id)
    if scene is None:
        return clip_id
    return _retarget_clip_ref(clip_id, scene, scene.visual_clips)


def _retarget_clip_ref(
    clip_id: str | None,
    scene: DevelopedScene,
    kept_clips: tuple[VisualClip, ...],
) -> str | None:
    if clip_id is None or not kept_clips:
        return clip_id
    scene_id = _scene_id_from_clip_ref(clip_id)
    if scene_id != scene.id:
        return clip_id
    clip_index = _clip_index_from_ref(clip_id)
    if clip_index is None or clip_index <= len(kept_clips):
        return clip_id
    return kept_clips[-1].id or f"{scene.id}_clip_{len(kept_clips):02d}"


def _scene_id_from_clip_ref(clip_id: str | None) -> str | None:
    if not clip_id:
        return None
    match = re.fullmatch(r"(.+?)[-_]clip[-_](\d+)", clip_id.strip(), re.IGNORECASE)
    if not match:
        return None
    return match.group(1)


def _clip_index_from_ref(clip_id: str | None) -> int | None:
    if not clip_id:
        return None
    match = re.fullmatch(r".+?[-_]clip[-_](\d+)", clip_id.strip(), re.IGNORECASE)
    if not match:
        return None
    return int(match.group(1))
