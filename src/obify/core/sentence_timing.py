"""Distribute visual clip durations across Whisper sentence boundaries.

Used by the assembler when a scene has multiple visuals and any of them
omit ``duration_sec``. The transcription's sentence-terminating words
('.', '?', '!') become segment boundaries; clips are mapped onto those
segments and durations are sized to cover the full voiceover.
"""
from __future__ import annotations

import re

from obify.core.transcription import Transcription


_TERMINATORS = (".", "?", "!")
_TOKEN_RE = re.compile(r"[A-Za-z0-9']+")


def _sentence_end_timestamps(transcription: Transcription) -> list[float]:
    return [
        w.end for w in transcription.words
        if w.text and w.text[-1] in _TERMINATORS
    ]


def _sentence_start_timestamps(transcription: Transcription) -> list[float]:
    boundaries = _sentence_end_timestamps(transcription)
    if not boundaries:
        return [0.0]
    starts = [0.0]
    starts.extend(boundaries[:-1])
    return starts


def _normalized_tokens(text: str) -> list[str]:
    return [match.group(0).lower() for match in _TOKEN_RE.finditer(text)]


def find_anchor_start_timestamp(
    transcription: Transcription,
    phrase: str,
) -> float | None:
    anchor_tokens = _normalized_tokens(phrase)
    if not anchor_tokens:
        return None
    words = [
        (index, _normalized_tokens(word.text))
        for index, word in enumerate(transcription.words)
    ]
    flat_tokens: list[tuple[str, int]] = []
    for word_index, tokens in words:
        for token in tokens:
            flat_tokens.append((token, word_index))
    if len(anchor_tokens) > len(flat_tokens):
        return None
    for start in range(len(flat_tokens) - len(anchor_tokens) + 1):
        window = [token for token, _ in flat_tokens[start : start + len(anchor_tokens)]]
        if window != anchor_tokens:
            continue
        word_index = flat_tokens[start][1]
        return transcription.words[word_index].start
    return None


def infer_visual_durations_from_anchors(
    raw_clips,
    transcription: Transcription,
    scene_duration: float,
) -> list[float] | None:
    if not raw_clips:
        return []
    starts = _clip_start_timestamps(raw_clips, transcription)
    if starts is None:
        return None
    durations: list[float] = []
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else scene_duration
        if end <= start:
            return None
        durations.append(end - start)
    return durations


def _clip_start_timestamps(raw_clips, transcription: Transcription) -> list[float] | None:
    starts: list[float] = []
    for clip in raw_clips:
        anchor = getattr(clip, "anchor", None)
        start = find_anchor_start_timestamp(transcription, anchor) if anchor else None
        if start is None:
            return None
        starts.append(start)
    if any(next_start < start for start, next_start in zip(starts, starts[1:])):
        return None
    return starts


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
