"""Pace strategy: distribute clips across Whisper sentence boundaries."""
from __future__ import annotations

from typing import TYPE_CHECKING

from obify.core.pace import PaceResult, register_pace_strategy

if TYPE_CHECKING:
    from obify.core.models import Scene
    from obify.core.settings import Settings
    from obify.core.transcription import Transcription


_TERMINATORS = (".", "?", "!")


def _sentence_end_timestamps(transcription: "Transcription") -> list[float]:
    return [
        w.end for w in transcription.words
        if w.text and w.text[-1] in _TERMINATORS
    ]


def compute_durations(
    scene: "Scene",
    transcription: "Transcription",
    scene_duration: float,
    settings: "Settings",
) -> PaceResult:
    n_clips = len(scene.visuals)
    if n_clips == 0:
        return PaceResult(durations=[])

    boundaries = _sentence_end_timestamps(transcription)

    if not boundaries or n_clips > len(boundaries):
        per = scene_duration / n_clips
        return PaceResult(durations=[per] * n_clips)

    segments = []
    prev = 0.0
    for b in boundaries:
        segments.append((prev, b))
        prev = b
    # Extend final segment to scene_duration so clip durations sum to VO length.
    if prev < scene_duration and segments:
        segments[-1] = (segments[-1][0], scene_duration)

    n_segments = len(segments)
    durations: list[float] = []

    if n_clips == n_segments:
        for s, e in segments:
            durations.append(e - s)
    else:
        for i in range(n_clips):
            seg_start_idx = (i * n_segments) // n_clips
            seg_end_idx = ((i + 1) * n_segments) // n_clips
            start = segments[seg_start_idx][0]
            end = segments[seg_end_idx - 1][1]
            durations.append(end - start)

    return PaceResult(durations=durations)


register_pace_strategy("sentences", compute_durations)
