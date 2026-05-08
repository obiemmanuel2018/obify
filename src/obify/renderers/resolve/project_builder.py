from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from obify.core.models import (
    IntroOutro,
    MotionVisual,
    Scene,
    SceneList,
    StillVisual,
)
from obify.renderers.resolve.driver import ResolveError


@dataclass
class BuiltProject:
    project: object  # Resolve Project
    timeline: object  # Resolve Timeline


def _seconds_to_frames(sec: float, framerate: int) -> int:
    return max(1, int(round(sec * framerate)))


def _import_or_get_clip(media_pool, path: Path):
    items = media_pool.ImportMedia([str(path)])
    if not items:
        raise ResolveError(f"failed to import {path}")
    return items[0]


def _set_project_settings(project, output) -> None:
    project.SetSetting("timelineResolutionWidth", str(output.width))
    project.SetSetting("timelineResolutionHeight", str(output.height))
    project.SetSetting("timelineFrameRate", f"{output.framerate}.0")


def _append_segment(media_pool, timeline, clip_item, duration_frames: int):
    """Append a media pool item to V1 with a fixed duration."""
    info = {
        "mediaPoolItem": clip_item,
        "startFrame": 0,
        "endFrame": duration_frames - 1,
        "trackIndex": 1,
        "mediaType": 1,  # video
    }
    return media_pool.AppendToTimeline([info])


def _append_audio(media_pool, timeline, clip_item, *,
                   start_frame: int, duration_frames: int, track_index: int):
    info = {
        "mediaPoolItem": clip_item,
        "startFrame": 0,
        "endFrame": duration_frames - 1,
        "trackIndex": track_index,
        "mediaType": 2,  # audio
        "recordFrame": start_frame,
    }
    return media_pool.AppendToTimeline([info])


def build(resolve, scene_list: SceneList) -> BuiltProject:
    """Create a Resolve project + timeline from a SceneList."""
    print(f"[obify.builder] GetProjectManager", flush=True)
    pm = resolve.GetProjectManager()
    print(f"[obify.builder] DeleteProject({scene_list.slug!r}) (idempotent)", flush=True)
    pm.DeleteProject(scene_list.slug)
    print(f"[obify.builder] CreateProject({scene_list.slug!r})", flush=True)
    project = pm.CreateProject(scene_list.slug)
    if project is None:
        raise ResolveError(f"could not create project {scene_list.slug!r}")

    print(f"[obify.builder] SetProjectSettings", flush=True)
    _set_project_settings(project, scene_list.output)

    media_pool = project.GetMediaPool()
    framerate = scene_list.output.framerate

    print(f"[obify.builder] CreateEmptyTimeline({scene_list.slug!r})", flush=True)
    timeline = media_pool.CreateEmptyTimeline(scene_list.slug)
    if timeline is None:
        raise ResolveError("could not create empty timeline")

    cursor_frames = 0

    def _append_visual(visual_path: Path, duration_sec: float):
        nonlocal cursor_frames
        clip = _import_or_get_clip(media_pool, visual_path)
        frames = _seconds_to_frames(duration_sec, framerate)
        _append_segment(media_pool, timeline, clip, frames)
        cursor_frames += frames

    def _append_vo(vo_path: Path, *, start_sec: float, duration_sec: float):
        clip = _import_or_get_clip(media_pool, vo_path)
        start_frame = _seconds_to_frames(start_sec, framerate)
        duration_frames = _seconds_to_frames(duration_sec, framerate)
        _append_audio(media_pool, timeline, clip,
                       start_frame=start_frame,
                       duration_frames=duration_frames,
                       track_index=1)

    if scene_list.intro:
        _append_visual(scene_list.intro.visual_path, scene_list.intro.duration_sec)

    for scene in scene_list.scenes:
        if isinstance(scene.visual, StillVisual):
            _append_visual(scene.visual.path, scene.duration_sec)
        elif isinstance(scene.visual, MotionVisual):
            _append_visual(scene.visual.path, scene.duration_sec)
        else:
            raise ResolveError(f"unknown visual type: {scene.visual!r}")
        _append_vo(scene.voiceover_path,
                    start_sec=scene.start_sec,
                    duration_sec=scene.duration_sec)

    if scene_list.outro:
        _append_visual(scene_list.outro.visual_path, scene_list.outro.duration_sec)

    if scene_list.audio.music:
        music_clip = _import_or_get_clip(media_pool, scene_list.audio.music.path)
        _append_audio(media_pool, timeline, music_clip,
                       start_frame=0,
                       duration_frames=_seconds_to_frames(
                           scene_list.total_duration_sec, framerate),
                       track_index=2)

    return BuiltProject(project=project, timeline=timeline)
