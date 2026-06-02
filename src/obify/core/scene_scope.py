from __future__ import annotations

from dataclasses import replace

from obify.core.models import (
    AmbienceSettings,
    AudioSettings,
    MusicSettings,
    Scene,
    SceneList,
    SoundEffectSettings,
)


class SceneScopeError(ValueError):
    pass


def scope_scene_list(scene_list: SceneList, scene_id: str) -> SceneList:
    """Return one production scene with overlapping episode audio cropped in place."""

    scene = next((item for item in scene_list.scenes if item.id == scene_id), None)
    if scene is None:
        raise SceneScopeError(f"unknown scene id: {scene_id!r}")
    window_start = scene.start_sec
    window_end = scene.start_sec + scene.duration_sec
    return SceneList(
        title=f"{scene_list.title} - {scene.id}",
        slug=f"{scene_list.slug}-{scene.id}",
        output=scene_list.output,
        scenes=[replace(scene, start_sec=0.0, transition_in=None)],
        audio=AudioSettings(
            music=_scope_audio_cues(scene_list.audio.music, window_start, window_end),
            sound_effects=_scope_audio_cues(
                scene_list.audio.sound_effects,
                window_start,
                window_end,
            ),
            ambience=_scope_audio_cues(scene_list.audio.ambience, window_start, window_end),
            voiceover_gain_db=scene_list.audio.voiceover_gain_db,
            voiceover_cleanup=scene_list.audio.voiceover_cleanup,
        ),
        intro=None,
        outro=None,
    )


def _scope_audio_cues(cues, window_start: float, window_end: float):
    scoped = []
    for cue in cues:
        cue_start = float(cue.start_sec)
        cue_end = cue_start + float(cue.duration_sec)
        overlap_start = max(cue_start, window_start)
        overlap_end = min(cue_end, window_end)
        if overlap_end <= overlap_start:
            continue
        scoped.append(
            replace(
                cue,
                start_sec=round(overlap_start - window_start, 6),
                duration_sec=round(overlap_end - overlap_start, 6),
                source_offset_sec=round(
                    float(getattr(cue, "source_offset_sec", 0.0))
                    + max(0.0, overlap_start - cue_start),
                    6,
                ),
            )
        )
    return scoped
