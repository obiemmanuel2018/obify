"""Distribute visual clip durations across Whisper sentence boundaries.

Used by the assembler when a scene has multiple visuals and any of them
omit ``duration_sec``. The transcription's sentence-terminating words
('.', '?', '!') become segment boundaries; clips are mapped onto those
segments and durations are sized to cover the full voiceover.
"""
from __future__ import annotations

from obify.core.transcription import Transcription


_TERMINATORS = (".", "?", "!")


def _sentence_end_timestamps(transcription: Transcription) -> list[float]:
    return [
        w.end for w in transcription.words
        if w.text and w.text[-1] in _TERMINATORS
    ]


def infer_visual_durations(
    n_clips: int,
    transcription: Transcription,
    scene_duration: float,
) -> list[float]:
    """Return per-clip durations summing to ``scene_duration``.

    Falls back to an equal split when the transcription has no sentence
    terminators or fewer terminators than clips.
    """
    if n_clips == 0:
        return []

    boundaries = _sentence_end_timestamps(transcription)
    if not boundaries or n_clips > len(boundaries):
        per = scene_duration / n_clips
        return [per] * n_clips

    segments: list[tuple[float, float]] = []
    prev = 0.0
    for b in boundaries:
        segments.append((prev, b))
        prev = b
    # Extend final segment to scene_duration so clip durations sum to VO length.
    if prev < scene_duration and segments:
        segments[-1] = (segments[-1][0], scene_duration)

    n_segments = len(segments)
    if n_clips == n_segments:
        return [e - s for s, e in segments]

    durations: list[float] = []
    for i in range(n_clips):
        seg_start_idx = (i * n_segments) // n_clips
        seg_end_idx = ((i + 1) * n_segments) // n_clips
        start = segments[seg_start_idx][0]
        end = segments[seg_end_idx - 1][1]
        durations.append(end - start)
    return durations
