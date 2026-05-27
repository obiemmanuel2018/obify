"""Infer visual clip timing from voiceover alignment."""
from __future__ import annotations

import re
from dataclasses import dataclass

from obify.core.transcription import Transcription


_TERMINATORS = (".", "?", "!")
_TOKEN_RE = re.compile(r"[A-Za-z0-9']+")


@dataclass(frozen=True)
class AnchorClipTiming:
    clip_id: str
    anchor: str | None
    start_sec: float | None
    duration_sec: float | None


@dataclass(frozen=True)
class AnchorTimingIssue:
    level: str
    message: str
    clip_id: str | None = None
    anchor: str | None = None


@dataclass(frozen=True)
class AnchorTimingReport:
    ok: bool
    clips: tuple[AnchorClipTiming, ...]
    issues: tuple[AnchorTimingIssue, ...]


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
    return _durations_from_anchor_starts(starts, scene_duration)


def validate_visual_anchors(
    raw_clips,
    transcription: Transcription,
    scene_duration: float,
    *,
    scene_id: str = "",
) -> AnchorTimingReport:
    """Return a strict, inspectable report for clip anchor timing.

    This is intentionally stricter and more verbose than
    ``infer_visual_durations_from_anchors``. The inference helper returns
    ``None`` so callers can fall back; validation records exactly which anchor
    failed and refuses to mark an anchored scene as OK unless every clip anchor
    resolves into a positive-duration timeline.
    """
    issues: list[AnchorTimingIssue] = []
    starts: list[float | None] = []
    clip_ids: list[str] = []

    for index, clip in enumerate(raw_clips, start=1):
        clip_id = getattr(clip, "id", None) or (
            f"{scene_id}_clip_{index:02d}" if scene_id else f"clip_{index:02d}"
        )
        anchor = getattr(clip, "anchor", None)
        clip_ids.append(clip_id)
        if not anchor:
            starts.append(None)
            issues.append(
                AnchorTimingIssue(
                    level="error",
                    message="missing anchor for inferred visual clip",
                    clip_id=clip_id,
                    anchor=None,
                )
            )
            continue
        start = find_anchor_start_timestamp(transcription, anchor)
        starts.append(start)
        if start is None:
            issues.append(
                AnchorTimingIssue(
                    level="error",
                    message="anchor phrase was not found in voiceover alignment",
                    clip_id=clip_id,
                    anchor=anchor,
                )
            )

    resolved_starts = [start for start in starts if start is not None]
    if len(resolved_starts) == len(starts):
        for index, (start, next_start) in enumerate(zip(resolved_starts, resolved_starts[1:])):
            if next_start <= start:
                issues.append(
                    AnchorTimingIssue(
                        level="error",
                        message=(
                            "anchor timestamps must be strictly increasing; "
                            f"{next_start:.2f}s follows {start:.2f}s"
                        ),
                        clip_id=clip_ids[index + 1],
                        anchor=getattr(raw_clips[index + 1], "anchor", None),
                    )
                )
        if resolved_starts and scene_duration <= resolved_starts[-1]:
            issues.append(
                AnchorTimingIssue(
                    level="error",
                    message=(
                        "final anchor starts at or after the measured scene duration "
                        f"({resolved_starts[-1]:.2f}s >= {scene_duration:.2f}s)"
                    ),
                    clip_id=clip_ids[-1],
                    anchor=getattr(raw_clips[-1], "anchor", None),
                )
            )

    clips: list[AnchorClipTiming] = []
    durations = None
    if not issues and len(resolved_starts) == len(starts) and bool(raw_clips):
        durations = _durations_from_anchor_starts(resolved_starts, scene_duration)
    for index, clip in enumerate(raw_clips):
        start = starts[index]
        duration = None
        if durations is not None:
            duration = durations[index]
        clips.append(
            AnchorClipTiming(
                clip_id=clip_ids[index],
                anchor=getattr(clip, "anchor", None),
                start_sec=start,
                duration_sec=duration,
            )
        )

    return AnchorTimingReport(
        ok=not any(issue.level == "error" for issue in issues),
        clips=tuple(clips),
        issues=tuple(issues),
    )


def _clip_start_timestamps(raw_clips, transcription: Transcription) -> list[float] | None:
    starts: list[float] = []
    for clip in raw_clips:
        anchor = getattr(clip, "anchor", None)
        start = find_anchor_start_timestamp(transcription, anchor) if anchor else None
        if start is None:
            return None
        starts.append(start)
    if any(next_start <= start for start, next_start in zip(starts, starts[1:])):
        return None
    return starts


def _durations_from_anchor_starts(starts: list[float], scene_duration: float) -> list[float] | None:
    """Return sequential visual durations whose switches happen at anchors.

    The first visual covers the lead-in from scene start. Each later visual
    starts exactly at its own anchor timestamp.
    """
    if not starts:
        return []
    if starts[-1] >= scene_duration:
        return None
    durations: list[float] = []
    for index, start in enumerate(starts):
        if index == 0:
            end = starts[index + 1] if index + 1 < len(starts) else scene_duration
            duration = end
        else:
            end = starts[index + 1] if index + 1 < len(starts) else scene_duration
            duration = end - start
        if duration <= 0:
            return None
        durations.append(duration)
    return durations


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
