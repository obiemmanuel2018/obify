from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from obify.domain import ScriptPlan, VoiceoverAlignment, VoiceoverAlignmentSegment, VoiceoverPlan


@dataclass(frozen=True)
class AlignmentWord:
    """One spoken word with provider timing."""

    text: str
    start_sec: float
    end_sec: float


_TOKEN_RE = re.compile(r"[A-Za-z0-9']+")
_AUDIO_TAG_RE = re.compile(r"\[[^\]]+\]")


def words_from_elevenlabs_forced_alignment(value: object) -> tuple[AlignmentWord, ...]:
    """Normalize ElevenLabs forced-alignment payload into timed words."""

    if not isinstance(value, dict):
        return ()
    raw_words = value.get("words")
    if not isinstance(raw_words, list):
        return ()
    words: list[AlignmentWord] = []
    for raw_word in raw_words:
        if not isinstance(raw_word, dict):
            continue
        try:
            text = str(raw_word["text"]).strip()
            start_sec = float(raw_word["start"])
            end_sec = float(raw_word["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if text and end_sec >= start_sec:
            words.append(AlignmentWord(text=text, start_sec=start_sec, end_sec=end_sec))
    return tuple(words)


def words_from_elevenlabs_character_alignment(value: object) -> tuple[AlignmentWord, ...]:
    """Normalize ElevenLabs character alignment into timed words."""

    if not isinstance(value, dict):
        return ()
    characters = value.get("characters")
    starts = value.get("character_start_times_seconds")
    ends = value.get("character_end_times_seconds")
    if not (isinstance(characters, list) and isinstance(starts, list) and isinstance(ends, list)):
        return ()

    words: list[AlignmentWord] = []
    chars: list[str] = []
    start_sec: float | None = None
    end_sec: float | None = None
    in_tag = False

    def flush() -> None:
        nonlocal chars, start_sec, end_sec
        text = "".join(chars).strip()
        if text and start_sec is not None and end_sec is not None:
            words.append(AlignmentWord(text=text, start_sec=start_sec, end_sec=end_sec))
        chars = []
        start_sec = None
        end_sec = None

    for index in range(min(len(characters), len(starts), len(ends))):
        char = str(characters[index])
        try:
            char_start = float(starts[index])
            char_end = float(ends[index])
        except (TypeError, ValueError):
            continue
        if char == "[":
            flush()
            in_tag = True
            continue
        if in_tag:
            if char == "]":
                in_tag = False
            continue
        if char.isspace():
            flush()
            continue
        if start_sec is None:
            start_sec = char_start
        end_sec = char_end
        chars.append(char)
    flush()
    return tuple(words)


def alignment_from_provider_metadata(script: ScriptPlan, voiceover: VoiceoverPlan) -> VoiceoverAlignment | None:
    """Build a VoiceoverAlignment from provider metadata when exact words exist."""

    forced_words = words_from_elevenlabs_forced_alignment(voiceover.metadata.get("forced_alignment"))
    if forced_words:
        return alignment_from_words(
            script,
            voiceover,
            forced_words,
            source=str(voiceover.metadata.get("alignment_source") or "elevenlabs_forced_alignment"),
        )
    character_words = words_from_elevenlabs_character_alignment(voiceover.metadata.get("alignment"))
    if character_words:
        return alignment_from_words(
            script,
            voiceover,
            character_words,
            source=str(voiceover.metadata.get("alignment_source") or "elevenlabs_character_alignment"),
        )
    return None


def alignment_from_words(
    script: ScriptPlan,
    voiceover: VoiceoverPlan,
    words: tuple[AlignmentWord, ...],
    *,
    source: str,
) -> VoiceoverAlignment | None:
    if not words:
        return None
    segments: list[VoiceoverAlignmentSegment] = []
    word_cursor = 0
    matched_all = True
    for index, segment in enumerate(script.segments, start=1):
        expected_tokens = _tokens(_segment_alignment_text(segment))
        if not expected_tokens:
            continue
        start_index = _find_token_window(words, expected_tokens, word_cursor)
        if start_index is None:
            matched_all = False
            start_index = word_cursor
            end_index = min(len(words) - 1, word_cursor + len(expected_tokens) - 1)
        else:
            end_index = min(len(words) - 1, start_index + len(expected_tokens) - 1)
        if start_index >= len(words) or end_index < start_index:
            matched_all = False
            break
        start_word = words[start_index]
        end_word = words[end_index]
        segments.append(
            VoiceoverAlignmentSegment(
                segment_id=f"alignment-{index:03d}",
                start_sec=round(start_word.start_sec, 3),
                end_sec=round(end_word.end_sec, 3),
                text=segment.text,
                scene_id=segment.scene_id,
                script_segment_id=segment.segment_id,
                confidence=0.95 if matched_all else 0.75,
                metadata={
                    "word_start_index": start_index,
                    "word_end_index": end_index,
                    "word_count": end_index - start_index + 1,
                    "alignment": "exact_token_match" if matched_all else "sequential_fallback",
                    "word_timings": tuple(
                        {"text": word.text, "start_sec": word.start_sec, "end_sec": word.end_sec}
                        for word in words[start_index : end_index + 1]
                    ),
                },
            )
        )
        word_cursor = end_index + 1

    if not segments:
        return None
    return VoiceoverAlignment(
        voiceover_asset_id=voiceover.asset_id,
        duration_sec=voiceover.duration_sec,
        segments=tuple(segments),
        source=source,
        metadata={
            "word_count": len(words),
            "script_segment_count": len(script.segments),
            "matched_all_segments": matched_all,
        },
    )


def _find_token_window(words: tuple[AlignmentWord, ...], expected_tokens: list[str], start_at: int) -> int | None:
    if not expected_tokens:
        return None
    word_tokens = [_tokens(word.text) for word in words]
    flat: list[tuple[str, int]] = []
    for word_index, tokens in enumerate(word_tokens):
        if word_index < start_at:
            continue
        for token in tokens:
            flat.append((token, word_index))
    if len(expected_tokens) > len(flat):
        return None
    for index in range(len(flat) - len(expected_tokens) + 1):
        window = [token for token, _ in flat[index : index + len(expected_tokens)]]
        if window == expected_tokens:
            return flat[index][1]
    return None


def _tokens(text: str) -> list[str]:
    return [match.group(0).lower() for match in _TOKEN_RE.finditer(text)]


def _segment_alignment_text(segment) -> str:
    if isinstance(segment.metadata, dict):
        value = segment.metadata.get("spoken_text")
        if isinstance(value, str) and value.strip():
            return value
        value = segment.metadata.get("tts_text")
        if isinstance(value, str) and value.strip():
            return _AUDIO_TAG_RE.sub(" ", value)
    return segment.text
