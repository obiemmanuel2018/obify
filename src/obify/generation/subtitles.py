from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from obify.domain import ScriptPlan, TimingPlan, VoiceoverAlignment, VoiceoverAlignmentSegment


@dataclass(frozen=True)
class SubtitleCue:
    """One displayable caption span."""

    cue_id: str
    start_sec: float
    end_sec: float
    text: str
    source: str
    scene_id: str | None = None
    script_segment_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def duration_sec(self) -> float:
        return max(0.0, self.end_sec - self.start_sec)


@dataclass(frozen=True)
class SubtitleFileSet:
    """Subtitle sidecar files written for a final assembly."""

    srt_path: Path
    ass_path: Path
    cue_count: int


@dataclass(frozen=True)
class _TimedWord:
    text: str
    start_sec: float
    end_sec: float
    scene_id: str | None = None
    script_segment_id: str | None = None


_WORD_RE = re.compile(r"\S+")
_SENTENCE_END_RE = re.compile(r"[.!?][\"')\]]*$")
_ASS_HIGHLIGHT_COLOUR = r"&H005ABFFF&"
_ASS_HIGHLIGHT_MIN_DURATION_SEC = 0.24
_ASS_HIGHLIGHT_FADE_MS = 60
_HIGHLIGHT_STOPWORDS = frozenset(
    {
        "a",
        "again",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "but",
        "for",
        "from",
        "in",
        "into",
        "is",
        "it",
        "its",
        "just",
        "maybe",
        "of",
        "on",
        "or",
        "our",
        "that",
        "there",
        "theres",
        "the",
        "their",
        "this",
        "to",
        "up",
        "was",
        "we",
        "when",
        "with",
        "without",
        "you",
        "your",
    }
)


def build_subtitle_cues(
    *,
    voiceover_alignment: VoiceoverAlignment | None = None,
    timing: TimingPlan | None = None,
    script: ScriptPlan | None = None,
    min_words_per_cue: int = 3,
    max_words_per_cue: int = 7,
    max_duration_sec: float = 2.4,
    max_chars_per_line: int = 42,
    max_lines: int = 2,
) -> tuple[SubtitleCue, ...]:
    """Build readable subtitle cues from the best timing source available."""

    if voiceover_alignment is not None:
        word_cues = _word_alignment_cues(
            voiceover_alignment,
            min_words_per_cue=min_words_per_cue,
            max_words_per_cue=max_words_per_cue,
            max_duration_sec=max_duration_sec,
            max_chars_per_line=max_chars_per_line,
            max_lines=max_lines,
        )
        if word_cues:
            return word_cues
        segment_cues = _segment_alignment_cues(
            voiceover_alignment,
            max_words_per_cue=max_words_per_cue,
            max_chars_per_line=max_chars_per_line,
            max_lines=max_lines,
        )
        if segment_cues:
            return segment_cues

    timing_cues = _timing_cues(
        timing,
        script,
        max_words_per_cue=max_words_per_cue,
        max_chars_per_line=max_chars_per_line,
        max_lines=max_lines,
    )
    if timing_cues:
        return timing_cues

    return _script_estimate_cues(
        script,
        max_words_per_cue=max_words_per_cue,
        max_chars_per_line=max_chars_per_line,
        max_lines=max_lines,
    )


def format_srt(cues: tuple[SubtitleCue, ...]) -> str:
    """Render cues as SubRip text."""

    blocks: list[str] = []
    for index, cue in enumerate(_valid_cues(cues), start=1):
        blocks.append(
            "\n".join(
                (
                    str(index),
                    f"{_srt_timestamp(cue.start_sec)} --> {_srt_timestamp(cue.end_sec)}",
                    _srt_text(cue.text),
                )
            )
        )
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def format_ass(cues: tuple[SubtitleCue, ...], *, caption_settings: dict[str, Any] | None = None) -> str:
    """Render cues as Advanced SubStation Alpha text for styled captions."""

    highlight = _caption_highlight_settings(caption_settings)
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        "PlayResX: 1920",
        "PlayResY: 1080",
        "",
        "[V4+ Styles]",
        (
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
            "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
            "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding"
        ),
        (
            "Style: ObifyCaption,Arial,64,&H00FFFFFF,&H000000FF,&H00000000,&H99000000,"
            "0,0,0,0,100,100,0,0,1,4,1,2,140,140,84,1"
        ),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for cue in _valid_cues(cues):
        lines.extend(_ass_dialogue_lines(cue, highlight=highlight))
    return "\n".join(lines) + "\n"


def write_subtitle_files(
    cues: tuple[SubtitleCue, ...],
    *,
    srt_path: Path,
    ass_path: Path,
    caption_settings: dict[str, Any] | None = None,
) -> SubtitleFileSet:
    """Write SRT and ASS subtitle sidecars for the same cues."""

    srt_path.parent.mkdir(parents=True, exist_ok=True)
    ass_path.parent.mkdir(parents=True, exist_ok=True)
    srt_path.write_text(format_srt(cues), encoding="utf-8")
    ass_path.write_text(format_ass(cues, caption_settings=caption_settings), encoding="utf-8")
    return SubtitleFileSet(srt_path=srt_path, ass_path=ass_path, cue_count=len(_valid_cues(cues)))


def _word_alignment_cues(
    alignment: VoiceoverAlignment,
    *,
    min_words_per_cue: int,
    max_words_per_cue: int,
    max_duration_sec: float,
    max_chars_per_line: int,
    max_lines: int,
) -> tuple[SubtitleCue, ...]:
    words = _alignment_words(alignment)
    if not words:
        return ()

    cues: list[SubtitleCue] = []
    current: list[_TimedWord] = []
    max_chars = max_chars_per_line * max_lines

    def flush() -> None:
        if not current:
            return
        cue_words = tuple(current)
        current.clear()
        cues.append(
            SubtitleCue(
                cue_id=f"subtitle-{len(cues) + 1:03d}",
                start_sec=round(cue_words[0].start_sec, 3),
                end_sec=round(max(cue_words[-1].end_sec, cue_words[0].start_sec + 0.1), 3),
                text=_caption_text([word.text for word in cue_words], max_chars_per_line=max_chars_per_line),
                source="word_alignment",
                scene_id=cue_words[0].scene_id,
                script_segment_id=cue_words[0].script_segment_id,
                metadata={
                    "alignment_source": alignment.source,
                    "word_count": len(cue_words),
                    "word_timings": [
                        {"text": word.text, "start_sec": word.start_sec, "end_sec": word.end_sec}
                        for word in cue_words
                    ],
                },
            )
        )

    for index, word in enumerate(words):
        current.append(word)
        text = " ".join(item.text for item in current)
        duration_sec = current[-1].end_sec - current[0].start_sec
        next_word = words[index + 1] if index + 1 < len(words) else None
        enough_words = len(current) >= max(1, min_words_per_cue)
        reached_word_limit = len(current) >= max_words_per_cue
        if reached_word_limit and _next_word_closes_sentence(current, next_word, max_chars=max_chars):
            reached_word_limit = False
        should_flush = (
            reached_word_limit
            or duration_sec >= max_duration_sec
            or len(text) >= max_chars
            or (enough_words and _SENTENCE_END_RE.search(word.text) is not None)
        )
        if should_flush:
            flush()
    flush()
    return tuple(cues)


def _segment_alignment_cues(
    alignment: VoiceoverAlignment,
    *,
    max_words_per_cue: int,
    max_chars_per_line: int,
    max_lines: int,
) -> tuple[SubtitleCue, ...]:
    cues: list[SubtitleCue] = []
    for segment in alignment.segments:
        cues.extend(
            _split_timed_text(
                cue_prefix="subtitle",
                start_index=len(cues) + 1,
                start_sec=segment.start_sec,
                end_sec=segment.end_sec,
                text=segment.text,
                source="segment_alignment",
                scene_id=segment.scene_id,
                script_segment_id=segment.script_segment_id,
                metadata={"alignment_source": alignment.source, "alignment_segment_id": segment.segment_id},
                max_words_per_cue=max_words_per_cue,
                max_chars_per_line=max_chars_per_line,
                max_lines=max_lines,
            )
        )
    return tuple(cues)


def _timing_cues(
    timing: TimingPlan | None,
    script: ScriptPlan | None,
    *,
    max_words_per_cue: int,
    max_chars_per_line: int,
    max_lines: int,
) -> tuple[SubtitleCue, ...]:
    if timing is None or not timing.cues:
        return ()
    script_by_segment_id = _script_by_segment_id(script)
    cues: list[SubtitleCue] = []
    for cue in timing.cues:
        text = cue.text
        if not text and cue.script_segment_id:
            segment = script_by_segment_id.get(cue.script_segment_id)
            text = segment.text if segment is not None else None
        if not text:
            continue
        cues.extend(
            _split_timed_text(
                cue_prefix="subtitle",
                start_index=len(cues) + 1,
                start_sec=cue.start_sec,
                end_sec=cue.end_sec,
                text=text,
                source="timing_cue",
                scene_id=cue.scene_id,
                script_segment_id=cue.script_segment_id,
                metadata={"timing_cue_id": cue.cue_id, "timing_source": cue.source},
                max_words_per_cue=max_words_per_cue,
                max_chars_per_line=max_chars_per_line,
                max_lines=max_lines,
            )
        )
    return tuple(cues)


def _script_estimate_cues(
    script: ScriptPlan | None,
    *,
    max_words_per_cue: int,
    max_chars_per_line: int,
    max_lines: int,
) -> tuple[SubtitleCue, ...]:
    if script is None or not script.segments:
        return ()
    cues: list[SubtitleCue] = []
    cursor_sec = 0.0
    for segment in script.segments:
        duration_sec = segment.estimated_duration_sec
        if duration_sec is None:
            duration_sec = max(3.0, len(_words(segment.text)) / 2.6)
        end_sec = cursor_sec + max(0.1, duration_sec)
        cues.extend(
            _split_timed_text(
                cue_prefix="subtitle",
                start_index=len(cues) + 1,
                start_sec=cursor_sec,
                end_sec=end_sec,
                text=segment.text,
                source="script_estimate",
                scene_id=segment.scene_id,
                script_segment_id=segment.segment_id,
                metadata={"estimated_duration_sec": round(duration_sec, 3)},
                max_words_per_cue=max_words_per_cue,
                max_chars_per_line=max_chars_per_line,
                max_lines=max_lines,
            )
        )
        cursor_sec = end_sec + 0.35
    return tuple(cues)


def _alignment_words(alignment: VoiceoverAlignment) -> tuple[_TimedWord, ...]:
    words: list[_TimedWord] = []
    for segment in alignment.segments:
        raw_words = segment.metadata.get("word_timings")
        if not isinstance(raw_words, (list, tuple)):
            continue
        for raw_word in raw_words:
            if not isinstance(raw_word, dict):
                continue
            word = _timed_word_from_mapping(raw_word, segment)
            if word is not None:
                words.append(word)
    return tuple(sorted(words, key=lambda item: (item.start_sec, item.end_sec)))


def _timed_word_from_mapping(raw_word: dict[str, Any], segment: VoiceoverAlignmentSegment) -> _TimedWord | None:
    try:
        text = str(raw_word["text"]).strip()
        start_sec = float(raw_word["start_sec"])
        end_sec = float(raw_word["end_sec"])
    except (KeyError, TypeError, ValueError):
        return None
    if not text or end_sec < start_sec:
        return None
    return _TimedWord(
        text=text,
        start_sec=start_sec,
        end_sec=end_sec,
        scene_id=segment.scene_id,
        script_segment_id=segment.script_segment_id,
    )


def _split_timed_text(
    *,
    cue_prefix: str,
    start_index: int,
    start_sec: float,
    end_sec: float,
    text: str,
    source: str,
    scene_id: str | None,
    script_segment_id: str | None,
    metadata: dict[str, Any],
    max_words_per_cue: int,
    max_chars_per_line: int,
    max_lines: int,
) -> tuple[SubtitleCue, ...]:
    words = _words(text)
    if not words or end_sec <= start_sec:
        return ()
    chunks = _word_chunks(
        words,
        max_words_per_cue=max_words_per_cue,
        max_chars=max_chars_per_line * max_lines,
    )
    if not chunks:
        return ()

    duration_sec = end_sec - start_sec
    total_words = sum(len(chunk) for chunk in chunks)
    cues: list[SubtitleCue] = []
    word_cursor = 0
    for index, chunk in enumerate(chunks):
        chunk_start = start_sec + duration_sec * (word_cursor / total_words)
        word_cursor += len(chunk)
        chunk_end = end_sec if index + 1 == len(chunks) else start_sec + duration_sec * (word_cursor / total_words)
        cues.append(
            SubtitleCue(
                cue_id=f"{cue_prefix}-{start_index + index:03d}",
                start_sec=round(chunk_start, 3),
                end_sec=round(max(chunk_end, chunk_start + 0.1), 3),
                text=_caption_text(chunk, max_chars_per_line=max_chars_per_line),
                source=source,
                scene_id=scene_id,
                script_segment_id=script_segment_id,
                metadata={**metadata, "word_count": len(chunk)},
            )
        )
    return tuple(cues)


def _word_chunks(words: list[str], *, max_words_per_cue: int, max_chars: int) -> list[list[str]]:
    chunks: list[list[str]] = []
    current: list[str] = []
    for index, word in enumerate(words):
        candidate = [*current, word]
        candidate_text = " ".join(candidate)
        next_word = words[index + 1] if index + 1 < len(words) else None
        reached_word_limit = len(candidate) > max_words_per_cue
        if reached_word_limit and _next_word_text_closes_sentence(candidate, next_word, max_chars=max_chars):
            reached_word_limit = False
        if current and (reached_word_limit or len(candidate_text) > max_chars):
            chunks.append(current)
            current = [word]
        else:
            current = candidate
        if len(current) >= 3 and _SENTENCE_END_RE.search(current[-1]) is not None:
            chunks.append(current)
            current = []
    if current:
        chunks.append(current)
    return chunks


def _next_word_closes_sentence(current: list[_TimedWord], next_word: _TimedWord | None, *, max_chars: int) -> bool:
    if next_word is None or _SENTENCE_END_RE.search(next_word.text) is None:
        return False
    return len(" ".join([*[word.text for word in current], next_word.text])) <= max_chars


def _next_word_text_closes_sentence(current: list[str], next_word: str | None, *, max_chars: int) -> bool:
    if next_word is None or _SENTENCE_END_RE.search(next_word) is None:
        return False
    return len(" ".join([*current, next_word])) <= max_chars


def _caption_text(words: list[str], *, max_chars_per_line: int) -> str:
    text = " ".join(words).strip()
    if len(text) <= max_chars_per_line:
        return text
    split_at = _best_line_break(words, max_chars_per_line=max_chars_per_line)
    if split_at is None:
        return text
    return f"{' '.join(words[:split_at])}\n{' '.join(words[split_at:])}"


def _best_line_break(words: list[str], *, max_chars_per_line: int) -> int | None:
    best: tuple[int, int] | None = None
    for index in range(1, len(words)):
        left = " ".join(words[:index])
        right = " ".join(words[index:])
        overflow = max(0, len(left) - max_chars_per_line) + max(0, len(right) - max_chars_per_line)
        balance = abs(len(left) - len(right))
        score = overflow * 100 + balance
        if best is None or score < best[0]:
            best = (score, index)
    return best[1] if best is not None else None


def _words(text: str) -> list[str]:
    return [match.group(0) for match in _WORD_RE.finditer(text)]


def _script_by_segment_id(script: ScriptPlan | None):
    if script is None:
        return {}
    return {segment.segment_id: segment for segment in script.segments}


def _valid_cues(cues: tuple[SubtitleCue, ...]) -> tuple[SubtitleCue, ...]:
    return tuple(cue for cue in cues if cue.text.strip() and cue.end_sec > cue.start_sec)


def _caption_highlight_settings(caption_settings: dict[str, Any] | None) -> dict[str, Any]:
    captions = caption_settings if isinstance(caption_settings, dict) else {}
    highlight = captions.get("highlight") if isinstance(captions.get("highlight"), dict) else {}
    enabled = highlight.get("enabled")
    mode = str(highlight.get("mode") or "smart").strip().lower()
    return {
        "enabled": enabled is not False and captions.get("enabled") is not False,
        "color": _ass_colour_from_hex(str(highlight.get("color") or "#FFBF5A")),
        "min_duration_sec": _positive_float(highlight.get("min_duration_sec"), _ASS_HIGHLIGHT_MIN_DURATION_SEC),
        "fade_ms": _non_negative_int(highlight.get("fade_ms"), _ASS_HIGHLIGHT_FADE_MS),
        "mode": mode if mode in {"all", "smart", "none"} else "smart",
    }


def _ass_dialogue_lines(cue: SubtitleCue, *, highlight: dict[str, Any]) -> list[str]:
    lines = [
        _ass_dialogue_line(
            layer=0,
            start_sec=cue.start_sec,
            end_sec=cue.end_sec,
            text=_ass_text(cue.text),
        )
    ]
    if not highlight["enabled"] or highlight["mode"] == "none":
        return lines
    timed_words = _cue_word_timings(cue)
    if not timed_words:
        return lines
    for index, start_sec, end_sec in _ass_highlight_events(cue, timed_words, highlight=highlight):
        lines.append(
            _ass_dialogue_line(
                layer=1,
                start_sec=start_sec,
                end_sec=end_sec,
                text=_ass_highlighted_text(
                    cue.text,
                    index,
                    colour=highlight["color"],
                    fade_ms=highlight["fade_ms"],
                ),
            )
        )
    return lines


def _ass_dialogue_line(*, layer: int, start_sec: float, end_sec: float, text: str) -> str:
    return (
        "Dialogue: "
        + ",".join(
            (
                str(layer),
                _ass_timestamp(start_sec),
                _ass_timestamp(end_sec),
                "ObifyCaption",
                "",
                "0000",
                "0000",
                "0000",
                "",
                text,
            )
        )
    )


def _ass_highlight_events(
    cue: SubtitleCue,
    timed_words: tuple[_TimedWord, ...],
    *,
    highlight: dict[str, Any],
) -> tuple[tuple[int, float, float], ...]:
    candidates = [
        (index, word)
        for index, word in enumerate(timed_words)
        if _should_highlight_word(word.text, mode=highlight["mode"])
    ]
    events: list[tuple[int, float, float]] = []
    for candidate_index, (word_index, word) in enumerate(candidates):
        start_sec = max(cue.start_sec, word.start_sec)
        natural_end_sec = min(cue.end_sec, word.end_sec)
        end_sec = max(natural_end_sec, start_sec + float(highlight["min_duration_sec"]))
        if candidate_index + 1 < len(candidates):
            next_word = candidates[candidate_index + 1][1]
            end_sec = min(end_sec, max(cue.start_sec, next_word.start_sec))
        end_sec = min(cue.end_sec, end_sec)
        if end_sec > start_sec:
            events.append((word_index, start_sec, end_sec))
    return tuple(events)


def _should_highlight_word(value: str, *, mode: str) -> bool:
    if mode == "all":
        return bool(_normalized_caption_word(value))
    word = _normalized_caption_word(value)
    if not word:
        return False
    if word in {"ai", "why"}:
        return True
    if len(word) < 4:
        return False
    return word not in _HIGHLIGHT_STOPWORDS


def _normalized_caption_word(value: str) -> str:
    word = re.sub(r"^[^\w]+|[^\w]+$", "", value.lower())
    return word.replace("'", "").replace("’", "")


def _cue_word_timings(cue: SubtitleCue) -> tuple[_TimedWord, ...]:
    raw_timings = cue.metadata.get("word_timings")
    if not isinstance(raw_timings, (list, tuple)):
        return ()
    words: list[_TimedWord] = []
    for raw_word in raw_timings:
        if not isinstance(raw_word, dict):
            continue
        try:
            text = str(raw_word["text"]).strip()
            start_sec = float(raw_word["start_sec"])
            end_sec = float(raw_word["end_sec"])
        except (KeyError, TypeError, ValueError):
            continue
        if text and end_sec > start_sec:
            words.append(_TimedWord(text=text, start_sec=start_sec, end_sec=end_sec))
    return tuple(words)


def _ass_highlighted_text(value: str, active_word_index: int, *, colour: str, fade_ms: int) -> str:
    parts: list[str] = [r"{\alpha&HFF&}"]
    word_index = -1
    for token in re.split(r"(\s+)", value):
        if not token:
            continue
        if token.isspace():
            parts.append(_ass_escape_fragment(token))
            continue
        word_index += 1
        escaped = _ass_escape_fragment(token)
        if word_index == active_word_index:
            parts.append(
                r"{\fad("
                + str(fade_ms)
                + ","
                + str(fade_ms)
                + r")\alpha&H00&\1c"
                + colour
                + r"\bord5}"
                + escaped
                + r"{\alpha&HFF&}"
            )
        else:
            parts.append(escaped)
    return "".join(parts)


def _srt_timestamp(value: float) -> str:
    millis = max(0, int(round(value * 1000)))
    hours, remainder = divmod(millis, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, milliseconds = divmod(remainder, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{milliseconds:03d}"


def _ass_timestamp(value: float) -> str:
    centiseconds = max(0, int(round(value * 100)))
    hours, remainder = divmod(centiseconds, 360_000)
    minutes, remainder = divmod(remainder, 6_000)
    seconds, centiseconds = divmod(remainder, 100)
    return f"{hours}:{minutes:02d}:{seconds:02d}.{centiseconds:02d}"


def _srt_text(value: str) -> str:
    return "\n".join(line.strip() for line in value.replace("\r", "").split("\n") if line.strip())


def _ass_text(value: str) -> str:
    text = _srt_text(value).replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
    return text.replace("\n", r"\N")


def _ass_escape_fragment(value: str) -> str:
    return value.replace("\r", "").replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", r"\N")


def _ass_colour_from_hex(value: str) -> str:
    match = re.fullmatch(r"#?([0-9A-Fa-f]{6})", value.strip())
    if match is None:
        return _ASS_HIGHLIGHT_COLOUR
    hex_value = match.group(1)
    red = hex_value[0:2]
    green = hex_value[2:4]
    blue = hex_value[4:6]
    return f"&H00{blue}{green}{red}&".upper()


def _positive_float(value: Any, fallback: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return fallback
    return parsed if parsed > 0 else fallback


def _non_negative_int(value: Any, fallback: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return fallback
    return parsed if parsed >= 0 else fallback
