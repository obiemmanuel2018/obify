from __future__ import annotations

from dataclasses import replace

from obify.core.settings import PlanningSettings
from obify.planning.development.models import DevelopedScene, DevelopedScript


def normalize_developed_script_budgets(
    script: DevelopedScript,
    *,
    settings: PlanningSettings,
) -> DevelopedScript:
    """Prune optional agent fields that exceed max production budgets.

    The prompt asks the model to rank every scene with production_priority.
    This defensive pass uses that ranking when the model still overproduces.
    """
    budgets = settings.development.budgets
    scenes = list(script.scenes)
    scenes = _prune_max_budget(scenes, "motion", budgets.motion_scenes.mode, budgets.motion_scenes.count)
    scenes = _prune_max_budget(scenes, "music", budgets.music_tracks.mode, budgets.music_tracks.count)
    scenes = _prune_max_budget(scenes, "sfx", budgets.sfx_cues.mode, budgets.sfx_cues.count)
    if tuple(scenes) == script.scenes:
        return script
    return replace(script, scenes=tuple(scenes))


def _prune_max_budget(
    scenes: list[DevelopedScene],
    field: str,
    mode: str,
    count: int,
) -> list[DevelopedScene]:
    if mode != "max":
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


def _cue_priority(scene: DevelopedScene, field: str, index: int) -> tuple[int, int]:
    score = getattr(scene.production_priority, field)
    return (score, -index)


def _has_value(value: str | None) -> bool:
    return bool(value and value.strip())
