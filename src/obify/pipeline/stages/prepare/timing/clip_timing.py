from __future__ import annotations

import re
from math import ceil, floor
from typing import Any

from obify.domain import TimingCue


DEFAULT_MAX_CLIP_DURATION_SEC = 7.0
DEFAULT_MIN_CLIP_DURATION_SEC = 2.0


def narration_chunk_plan(
    text: str,
    *,
    duration_sec: float,
    max_clip_duration_sec: float,
    min_clip_duration_sec: float,
) -> tuple[dict[str, Any], ...]:
    cleaned = " ".join(text.split())
    if not cleaned:
        return (_chunk_item("Untitled narration span.", index=1, count=1, split_source="empty"),)
    target_count = _target_clip_count(
        duration_sec,
        max_clip_duration_sec=max_clip_duration_sec,
        min_clip_duration_sec=min_clip_duration_sec,
    )
    expanded: list[tuple[str, str]] = list(_semantic_chunks(cleaned, target_count=target_count))
    if not expanded:
        sentence_chunks = tuple(
            chunk.strip() for chunk in re.split(r"(?<=[.!?;])\s+", cleaned) if chunk.strip()
        )
        expanded = []
        for chunk in sentence_chunks or (cleaned,):
            words = chunk.split()
            if len(words) <= 28:
                expanded.append((chunk, "sentence"))
                continue
            for start in range(0, len(words), 24):
                expanded.append((" ".join(words[start : start + 24]), "long_sentence"))
    if target_count < len(expanded):
        expanded = [
            (text, "merged_semantic")
            for text in _merge_evenly(tuple(text for text, _source in expanded), target_count)
        ]
    if target_count > len(expanded):
        expanded = [(text, "semantic_even_split") for text in _split_semantically(cleaned, target_count)]
    return tuple(
        _chunk_item(chunk, index=index, count=len(expanded), split_source=source)
        for index, (chunk, source) in enumerate(expanded, start=1)
    )


def clip_density_settings(settings: dict[str, Any]) -> dict[str, float]:
    raw = settings.get("clip_planning")
    raw_settings = raw if isinstance(raw, dict) else settings
    max_duration = _float_setting(
        raw_settings.get("max_clip_duration_sec"),
        default=DEFAULT_MAX_CLIP_DURATION_SEC,
        minimum=DEFAULT_MIN_CLIP_DURATION_SEC,
        maximum=20.0,
    )
    min_duration = _float_setting(
        raw_settings.get("min_clip_duration_sec"),
        default=DEFAULT_MIN_CLIP_DURATION_SEC,
        minimum=1.0,
        maximum=max_duration,
    )
    return {"max_clip_duration_sec": max_duration, "min_clip_duration_sec": min_duration}


def allocate_spans(
    start_sec: float, end_sec: float, chunks: tuple[str, ...]
) -> tuple[tuple[float, float], ...]:
    duration = max(0.0, end_sec - start_sec)
    if not chunks:
        return ((round(start_sec, 3), round(end_sec, 3)),)
    cursor = start_sec
    spans: list[tuple[float, float]] = []
    step = duration / len(chunks)
    for index, _chunk in enumerate(chunks, start=1):
        next_cursor = end_sec if index == len(chunks) else start_sec + (step * index)
        spans.append((round(cursor, 3), round(next_cursor, 3)))
        cursor = next_cursor
    return tuple(spans)


def allocate_word_anchored_spans(
    cue: TimingCue, chunks: tuple[str, ...]
) -> tuple[tuple[float, float], ...]:
    raw_words = cue.metadata.get("word_timings")
    if not isinstance(raw_words, (tuple, list)) or not raw_words:
        return ()
    words: list[tuple[float, float]] = []
    for raw_word in raw_words:
        if not isinstance(raw_word, dict):
            return ()
        try:
            start_sec = float(raw_word["start_sec"])
            end_sec = float(raw_word["end_sec"])
        except (KeyError, TypeError, ValueError):
            return ()
        if end_sec < start_sec:
            return ()
        words.append((start_sec, end_sec))
    word_counts = [len(re.findall(r"[A-Za-z0-9']+", chunk)) for chunk in chunks]
    if not word_counts or sum(word_counts) > len(words):
        return ()
    cursor = 0
    spans: list[tuple[float, float]] = []
    for index, word_count in enumerate(word_counts):
        next_cursor = min(len(words), cursor + max(1, word_count))
        if next_cursor <= cursor:
            return ()
        start = cue.start_sec if index == 0 else spans[-1][1]
        end = cue.end_sec if index == len(word_counts) - 1 else words[next_cursor - 1][1]
        if end <= start:
            return ()
        spans.append((round(start, 3), round(end, 3)))
        cursor = next_cursor
    return tuple(spans)


def _target_clip_count(
    duration_sec: float, *, max_clip_duration_sec: float, min_clip_duration_sec: float
) -> int:
    duration = max(0.0, duration_sec)
    if duration <= 0:
        return 1
    minimum = max(1, ceil(duration / max_clip_duration_sec))
    maximum = (
        max(minimum, floor(duration / min_clip_duration_sec))
        if min_clip_duration_sec > 0
        else minimum
    )
    return min(maximum, minimum)


def _semantic_chunks(text: str, *, target_count: int) -> tuple[tuple[str, str], ...]:
    if target_count <= 1:
        return ((text, "single_semantic_span"),)
    candidates = _semantic_candidates(text)
    if len(candidates) >= target_count:
        return tuple((item, "semantic_phrase") for item in _merge_evenly(candidates, target_count))
    if len(candidates) > 1:
        return tuple((item, "semantic_phrase") for item in candidates)
    return ()


def _split_semantically(text: str, count: int) -> tuple[str, ...]:
    candidates = _semantic_candidates(text)
    return _merge_evenly(candidates, count) if len(candidates) >= count else _split_evenly(text, count)


def _semantic_candidates(text: str) -> tuple[str, ...]:
    cleaned = " ".join(text.split())
    if not cleaned:
        return ()
    pieces = [
        piece.strip(" ,;:")
        for piece in re.split(
            r"(?<=[.!?;:])\s+|\s+(?=(?:but|however|then|instead|because|so|yet|meanwhile|until|while|when|where|what|why)\b)",
            cleaned,
            flags=re.IGNORECASE,
        )
        if piece.strip(" ,;:")
    ]
    refined: list[str] = []
    for piece in pieces:
        refined.extend((piece,) if len(piece.split()) <= 26 else _split_on_commas_or_evenly(piece))
    return tuple(_merge_tiny_chunks(tuple(refined)))


def _split_on_commas_or_evenly(text: str) -> tuple[str, ...]:
    comma_chunks = tuple(chunk.strip(" ,") for chunk in re.split(r",\s+", text) if chunk.strip(" ,"))
    if len(comma_chunks) > 1 and all(len(chunk.split()) >= 4 for chunk in comma_chunks):
        return comma_chunks
    return _split_evenly(text, max(2, ceil(len(text.split()) / 20)))


def _merge_tiny_chunks(chunks: tuple[str, ...]) -> tuple[str, ...]:
    merged: list[str] = []
    pending = ""
    for chunk in chunks:
        candidate = f"{pending} {chunk}".strip() if pending else chunk
        if len(candidate.split()) < 5:
            pending = candidate
            continue
        merged.append(candidate)
        pending = ""
    if pending:
        if merged:
            merged[-1] = f"{merged[-1]} {pending}".strip()
        else:
            merged.append(pending)
    return tuple(merged)


def _chunk_item(text: str, *, index: int, count: int, split_source: str) -> dict[str, Any]:
    role, reason = _semantic_role(text, index=index, count=count)
    return {"text": text, "semantic_role": role, "reason": reason, "split_source": split_source}


def _semantic_role(text: str, *, index: int, count: int) -> tuple[str, str]:
    lowered = text.lower()
    if index == 1:
        return "opening_hook", "first visual beat should earn attention quickly"
    if re.search(r"\b(but|however|yet|instead|until|except)\b", lowered):
        return "contrast_turn", "narration changes direction or reveals contradiction"
    if re.search(r"\b(according|data|study|report|record|document|source|evidence|found|showed|revealed)\b", lowered):
        return "evidence", "narration introduces proof or source material"
    if re.search(r"\b(so|because|therefore|which means|as a result|that is why)\b", lowered):
        return "consequence", "narration explains cause or consequence"
    if "?" in text or re.search(r"^\s*(why|what|how|who|where|when)\b", lowered):
        return "viewer_question", "narration asks or implies a question"
    if re.search(r"\b(no one|nothing|empty|missing|vanished|absent|silence|without)\b", lowered):
        return "absence", "narration emphasizes what is missing"
    if index == count:
        return "payoff_or_bridge", "final visual beat should land the thought or pull forward"
    return "development", "narration develops the current idea"


def _split_evenly(text: str, count: int) -> tuple[str, ...]:
    words = text.split()
    if count <= 1 or len(words) <= count:
        return (text,)
    chunks: list[str] = []
    for index in range(count):
        start = round(index * len(words) / count)
        end = round((index + 1) * len(words) / count)
        selected = words[start:end] or words[start : start + 1]
        if selected:
            chunks.append(" ".join(selected))
    return tuple(chunks)


def _merge_evenly(chunks: tuple[str, ...], count: int) -> tuple[str, ...]:
    if count <= 1:
        return (" ".join(chunks),)
    if len(chunks) <= count:
        return chunks
    merged: list[str] = []
    for index in range(count):
        start = round(index * len(chunks) / count)
        end = round((index + 1) * len(chunks) / count)
        selected = chunks[start:end] or chunks[start : start + 1]
        merged.append(" ".join(selected))
    return tuple(item for item in merged if item)


def _float_setting(value: Any, *, default: float, minimum: float, maximum: float) -> float:
    if isinstance(value, (int, float)):
        candidate = float(value)
    elif isinstance(value, str) and value.strip():
        try:
            candidate = float(value)
        except ValueError:
            return default
    else:
        return default
    return max(minimum, min(maximum, candidate))
