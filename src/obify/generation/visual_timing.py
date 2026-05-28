from __future__ import annotations

from pathlib import Path

from obify.core.manifest import load_manifest
from obify.core.sentence_timing import infer_visual_durations_from_anchors
from obify.core.transcription import transcribe
from obify.generation.timing import (
    _voiceover_path,
    load_voiceover_alignment_cache,
)


def visual_clip_windows(
    video_dir: Path,
    voiceover_durations: dict[str, float],
    *,
    purpose: str,
) -> dict[str, tuple[float, float]]:
    manifest = load_manifest(video_dir / "manifest.yaml")
    voiceover_alignments = load_voiceover_alignment_cache(video_dir)

    windows: dict[str, tuple[float, float]] = {}
    cursor = float(manifest.intro.duration_sec) if manifest.intro else 0.0
    for scene in manifest.scenes:
        if scene.voiceover is None:
            raise ValueError(
                f"scene {scene.id!r}: {purpose} clip timing requires measured voiceover"
            )
        try:
            scene_duration = voiceover_durations[scene.id]
        except KeyError as exc:
            raise ValueError(
                f"scene {scene.id!r} is missing voiceover timing for {purpose} alignment"
            ) from exc

        durations = visual_clip_durations(
            video_dir,
            scene,
            scene_duration,
            voiceover_alignments.get(scene.id),
            purpose=purpose,
        )
        clip_cursor = cursor
        for index, (clip, duration) in enumerate(zip(scene.visuals, durations), start=1):
            clip_id = clip.id or f"{scene.id}_clip_{index:02d}"
            window = (round(clip_cursor, 2), round(float(duration or 0.0), 2))
            for key in clip_id_lookup_keys(clip_id):
                windows[key] = window
            clip_cursor += float(duration or 0.0)
        cursor += float(scene_duration)
    return windows


def visual_clip_durations(
    video_dir: Path,
    scene,
    scene_duration: float,
    voiceover_alignment,
    *,
    purpose: str,
) -> list[float]:
    raw_clips = scene.visuals
    if len(raw_clips) <= 1:
        return distribute_visual_durations(raw_clips, scene_duration)

    transcription = voiceover_alignment
    if transcription is None:
        transcription = transcribe(_voiceover_path(video_dir, scene.voiceover))
    durations = infer_visual_durations_from_anchors(
        raw_clips,
        transcription,
        scene_duration,
    )
    if durations is None:
        raise ValueError(
            f"scene {scene.id!r}: {purpose} clip timing requires valid visual anchors"
        )
    return durations


def distribute_visual_durations(raw_clips, scene_duration: float) -> list[float]:
    if not raw_clips:
        return []
    return [scene_duration / len(raw_clips)] * len(raw_clips)


def clip_id_lookup_keys(clip_id: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys((clip_id, clip_id.replace("-", "_"), clip_id.replace("_", "-"))))
