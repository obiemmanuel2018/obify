from __future__ import annotations

from pathlib import Path
from typing import Any

from obify.core.asset_resolver import AssetResolutionError, resolve_asset
from obify.core.manifest.context import ManifestContext
from obify.core.manifest.model import ManifestModel
from obify.core.manifest.schemas import EpisodeAnalysis, MusicPlan, SceneShotPlan, ShotPlan
from obify.core.models import KEN_BURNS_VARIANTS


class ManifestCompileError(ValueError):
    pass


_STILL_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
_MOTION_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm"}
_MIN_VISUAL_DURATION_SEC = 1.0
_SEVERE_GAP_SEC = 2.0
_SEVERE_OVERLAP_SEC = 1.0


def compile_manifest(
    context: ManifestContext,
    analysis: EpisodeAnalysis,
    shot_plan: ShotPlan,
    music_plan: MusicPlan | None = None,
) -> ManifestModel:
    """Compile typed planning artifacts into the final manifest schema."""
    scenes_by_id = {scene.scene_id: scene for scene in shot_plan.scenes}
    scenes = [
        _compile_scene(context, scene, scenes_by_id.get(scene.id))
        for scene in analysis.scenes
    ]
    manifest_data: dict[str, Any] = {
        "version": 1,
        "title": analysis.title,
        "slug": analysis.slug,
        "output": _compile_output(context),
        "scenes": scenes,
        "audio": _compile_audio(context, music_plan, scenes=scenes),
    }
    return ManifestModel.model_validate(manifest_data)


def _compile_output(context: ManifestContext) -> dict[str, Any]:
    defaults = context.channel_defaults.get("output") or {}
    if not isinstance(defaults, dict):
        defaults = {}
    return {
        "resolution": defaults.get("resolution", "1920x1080"),
        "framerate": defaults.get("framerate", 30),
        "format": defaults.get("format", "mp4"),
        "codec": defaults.get("codec", "h264"),
        **{
            key: value
            for key, value in defaults.items()
            if key not in {"resolution", "framerate", "format", "codec"}
        },
    }


def _compile_scene(
    context: ManifestContext,
    scene,
    scene_shots: SceneShotPlan | None,
) -> dict[str, Any]:
    voiceover = _canonical_voiceover_path(context, scene.voiceover)
    _resolve_or_raise(context, voiceover, label="voiceover asset")
    if scene_shots is None:
        raise ManifestCompileError(f"missing shot plan for scene {scene.id}")
    if not scene_shots.shots:
        raise ManifestCompileError(f"shot plan for scene {scene.id} has no shots")

    planned_shots = sorted(scene_shots.shots, key=lambda shot: (shot.start_sec, shot.end_sec))
    durations = _normalise_durations(planned_shots, scene.duration_sec, scene.id)

    visuals = []
    for shot, duration in zip(planned_shots, durations, strict=True):
        visuals.append(_compile_visual(context, shot, duration))

    data: dict[str, Any] = {
        "id": scene.id,
        "voiceover": voiceover,
        "visuals": visuals,
    }
    if scene.transition_hint is not None:
        data["transition_in"] = scene.transition_hint
    return data


def _canonical_voiceover_path(context: ManifestContext, rel_path: str) -> str:
    """Map bare LLM voiceover filenames back to the episode voiceover folder."""
    cleaned = rel_path.strip().replace("\\", "/")
    if "/" in cleaned:
        return cleaned

    candidate = f"assets/voiceover/{cleaned}"
    if (context.video_dir / candidate).exists():
        return candidate

    matches = [voiceover.path for voiceover in context.voiceovers if Path(voiceover.path).name == cleaned]
    if len(matches) == 1:
        return matches[0]
    return cleaned


def _compile_visual(context: ManifestContext, shot, duration: float) -> dict[str, Any]:
    asset_path = _canonical_asset_path(
        context,
        shot.asset_path,
        allowed_kinds={"stills", "motion", "shared_stills", "shared_motion"},
    )
    _resolve_or_raise(context, asset_path, label="visual asset")
    suffix = Path(asset_path).suffix.lower()
    if suffix in _STILL_SUFFIXES:
        return {
            "type": "still",
            "path": asset_path,
            "fit": shot.still_fit,
            "ken_burns": shot.ken_burns_hint or "slow_zoom_in",
            "duration_sec": duration,
        }
    if suffix in _MOTION_SUFFIXES:
        return {
            "type": "motion",
            "path": asset_path,
            "fit": shot.motion_fit,
            "duration_sec": duration,
        }
    raise ManifestCompileError(f"unsupported visual asset type: {asset_path}")


def _normalise_durations(planned_shots: list, scene_duration: float, scene_id: str) -> list[float]:
    if scene_duration <= 0:
        raise ManifestCompileError("scene duration must be positive")
    if not planned_shots:
        return []

    windows = [
        _clamped_window(shot.start_sec, shot.end_sec, scene_duration, scene_id)
        for shot in planned_shots
    ]
    _validate_window_continuity(windows, scene_duration, scene_id)
    windows = _make_continuous_windows(windows, scene_duration, scene_id)

    raw = [end - start for start, end in windows]
    min_duration = _minimum_duration(scene_duration, len(raw))
    durations = _scale_with_minimum(raw, scene_duration, min_duration)
    durations = [round(duration, 2) for duration in durations]
    _absorb_rounding_delta(durations, scene_duration)
    return durations


def _clamped_window(
    start_sec: float,
    end_sec: float,
    scene_duration: float,
    scene_id: str,
) -> tuple[float, float]:
    start = min(max(start_sec, 0.0), scene_duration)
    end = min(max(end_sec, 0.0), scene_duration)
    if end <= start:
        raise ManifestCompileError(
            f"scene {scene_id} has an invalid shot window after clamping: "
            f"{start_sec:.2f}-{end_sec:.2f}s"
        )
    return start, end


def _validate_window_continuity(
    windows: list[tuple[float, float]],
    scene_duration: float,
    scene_id: str,
) -> None:
    first_gap = windows[0][0]
    if first_gap > _SEVERE_GAP_SEC:
        raise ManifestCompileError(
            f"scene {scene_id} has a severe opening gap before the first shot: "
            f"{first_gap:.2f}s"
        )

    for previous, current in zip(windows, windows[1:]):
        previous_end = previous[1]
        current_start = current[0]
        if current_start <= previous[0]:
            raise ManifestCompileError(
                f"scene {scene_id} has ambiguous shot ordering around "
                f"{current_start:.2f}s"
            )


def _make_continuous_windows(
    windows: list[tuple[float, float]],
    scene_duration: float,
    scene_id: str,
) -> list[tuple[float, float]]:
    """Convert sentence windows into continuous visual coverage.

    Whisper sentence beats often have pauses between them. The manifest stores
    visual durations sequentially, not absolute timestamps, so the right
    behavior is to hold through gaps and trim overlaps at the next shot start.
    """
    if not windows:
        return []

    continuous: list[tuple[float, float]] = []
    for index, (start, end) in enumerate(windows):
        if index + 1 < len(windows):
            next_start = windows[index + 1][0]
            end = next_start
        else:
            end = scene_duration
        if end <= start:
            raise ManifestCompileError(
                f"scene {scene_id} has an invalid shot boundary after timing "
                f"normalization: {start:.2f}-{end:.2f}s"
            )
        continuous.append((start, end))
    return continuous


def _minimum_duration(scene_duration: float, n_visuals: int) -> float:
    if n_visuals <= 0:
        return 0.01
    if scene_duration < _MIN_VISUAL_DURATION_SEC * n_visuals:
        return max(0.01, scene_duration / n_visuals)
    return _MIN_VISUAL_DURATION_SEC


def _scale_with_minimum(
    raw: list[float],
    scene_duration: float,
    min_duration: float,
) -> list[float]:
    if not raw:
        return []
    total_min = min_duration * len(raw)
    if total_min >= scene_duration:
        return [scene_duration / len(raw)] * len(raw)

    remaining = scene_duration - total_min
    excess = [max(0.0, duration - min_duration) for duration in raw]
    total_excess = sum(excess)
    if total_excess <= 0:
        return [scene_duration / len(raw)] * len(raw)
    return [
        min_duration + (remaining * shot_excess / total_excess)
        for shot_excess in excess
    ]


def _absorb_rounding_delta(durations: list[float], scene_duration: float) -> None:
    if not durations:
        return
    delta = round(scene_duration - sum(durations), 2)
    if delta == 0:
        return
    index = max(range(len(durations)), key=lambda i: durations[i])
    durations[index] = round(max(0.01, durations[index] + delta), 2)
    final_delta = round(scene_duration - sum(durations), 2)
    if final_delta:
        index = max(range(len(durations)), key=lambda i: durations[i])
        durations[index] = round(max(0.01, durations[index] + final_delta), 2)


def _compile_audio(
    context: ManifestContext,
    music_plan: MusicPlan | None,
    *,
    scenes: list[dict[str, Any]],
) -> dict[str, Any]:
    defaults = context.channel_defaults.get("audio") or {}
    if not isinstance(defaults, dict):
        defaults = {}
    audio: dict[str, Any] = dict(defaults)
    audio["music"] = []

    if music_plan is not None:
        final_cue_index = _final_music_cue_index(music_plan)
        final_shot_start = _final_shot_start_sec(scenes)
        for index, cue in enumerate(music_plan.cues):
            path = _canonical_asset_path(
                context,
                cue.path,
                allowed_kinds={"music", "shared_music"},
            )
            _resolve_or_raise(context, path, label="music asset")
            payload = cue.model_dump(exclude={"reason"}, exclude_none=True)
            payload["path"] = path
            if index == final_cue_index and final_shot_start is not None:
                _end_music_before_final_shot(payload, final_shot_start)
            audio["music"].append(payload)
    return audio


def _final_music_cue_index(music_plan: MusicPlan) -> int | None:
    if not music_plan.cues:
        return None
    return max(range(len(music_plan.cues)), key=lambda index: (music_plan.cues[index].start_sec, index))


def _final_shot_start_sec(scenes: list[dict[str, Any]]) -> float | None:
    if not scenes:
        return None
    total_before_final_scene = 0.0
    for scene in scenes[:-1]:
        total_before_final_scene += _scene_duration_sec(scene)

    final_visuals = scenes[-1].get("visuals") or []
    if len(final_visuals) < 2:
        return None
    start_in_final_scene = sum(
        float(visual.get("duration_sec") or 0.0)
        for visual in final_visuals[:-1]
    )
    final_shot_start = round(total_before_final_scene + start_in_final_scene, 2)
    return final_shot_start if final_shot_start > 0 else None


def _scene_duration_sec(scene: dict[str, Any]) -> float:
    return sum(
        float(visual.get("duration_sec") or 0.0)
        for visual in scene.get("visuals") or []
    )


def _end_music_before_final_shot(payload: dict[str, Any], final_shot_start: float) -> None:
    start_sec = min(float(payload.get("start_sec") or 0.0), final_shot_start)
    duration_sec = round(final_shot_start - start_sec, 2)
    if duration_sec <= 0:
        return
    payload["align"] = "start"
    payload["extend_to"] = "duration"
    payload["start_sec"] = round(start_sec, 2)
    payload["duration_sec"] = duration_sec
    payload["end_offset_sec"] = 0.0


def _canonical_asset_path(
    context: ManifestContext,
    rel_path: str,
    *,
    allowed_kinds: set[str],
) -> str:
    cleaned = rel_path.strip().replace("\\", "/")
    if "/" in cleaned:
        return cleaned

    matches = [
        asset.path
        for asset in context.assets
        if asset.kind in allowed_kinds and Path(asset.path).name == cleaned
    ]
    unique = sorted(set(matches))
    if len(unique) == 1:
        return unique[0]
    return cleaned


def _resolve_or_raise(context: ManifestContext, rel_path: str, *, label: str) -> None:
    try:
        resolve_asset(
            rel_path,
            base=context.video_dir,
            allowed_base=_asset_root_for_context(context.video_dir),
        )
    except AssetResolutionError as exc:
        raise ManifestCompileError(f"{label} {rel_path!r}: {exc}") from exc


def _asset_root_for_context(video_dir: Path) -> Path:
    if video_dir.parent.name == "videos":
        return video_dir.parent.parent
    return video_dir


def normalise_ken_burns_hint(value: str | None) -> str:
    if value in KEN_BURNS_VARIANTS:
        return value
    return "slow_zoom_in"
