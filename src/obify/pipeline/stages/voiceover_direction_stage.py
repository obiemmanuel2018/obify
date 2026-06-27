from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any

from obify.domain import ScriptPlan, ScriptSegment, VoiceoverChunk, VoiceoverChunkPlan
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState


_YEAR_RE = re.compile(r"\b(1[5-9]\d{2}|20\d{2}|21\d{2})\b")
_MONEY_RE = re.compile(r"\$(\d{1,3}(?:,\d{3})*|\d+)(?:\.(\d{1,2}))?")
_PERCENT_RE = re.compile(r"\b(\d+(?:\.\d+)?)%")
_NUMBER_RE = re.compile(r"\b\d+(?:,\d{3})*(?:\.\d+)?\b")
_ABBREVIATIONS = {
    "Dr.": "Doctor",
    "Mr.": "Mister",
    "Mrs.": "Missus",
    "Prof.": "Professor",
    "vs.": "versus",
    "etc.": "et cetera",
    "U.S.": "United States",
    "U.K.": "United Kingdom",
}
_ONES = (
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
)
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")


@dataclass(frozen=True)
class VoiceoverDirectionStage:
    """Prepare script narration for expressive, reliable ElevenLabs generation."""

    name: str = "voiceover_direction"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        if state.voiceover_chunks is not None:
            return state

        script = state.require_script()
        config = _voiceover_config(context.settings)
        directed_segments = tuple(_direct_segment(segment, config=config) for segment in script.segments)
        directed_script = replace(
            script,
            segments=directed_segments,
            metadata={
                **script.metadata,
                "voiceover_direction": {
                    "stage": self.name,
                    "mode": config["mode"],
                    "style": config["style"],
                    "tag_density": config["tag_density"],
                },
            },
        )
        chunk_plan = _chunk_plan(directed_script, config=config)
        return state.with_script(directed_script).with_voiceover_chunks(chunk_plan)


def _voiceover_config(settings: dict[str, Any]) -> dict[str, Any]:
    voiceover = settings.get("voiceover") if isinstance(settings.get("voiceover"), dict) else {}
    chunking = voiceover.get("chunking") if isinstance(voiceover.get("chunking"), dict) else {}
    performance = voiceover.get("performance") if isinstance(voiceover.get("performance"), dict) else {}
    assembly = voiceover.get("assembly") if isinstance(voiceover.get("assembly"), dict) else {}
    return {
        "mode": str(voiceover.get("mode") or "chunked"),
        "min_duration_sec": _float_setting(chunking.get("min_duration_sec"), default=25.0),
        "target_duration_sec": _float_setting(chunking.get("target_duration_sec"), default=60.0),
        "max_duration_sec": _float_setting(chunking.get("max_duration_sec"), default=90.0),
        "merge_short_scenes": chunking.get("merge_short_scenes") is not False,
        "style": str(performance.get("style") or "cinematic_documentary"),
        "pace": str(performance.get("pace") or "measured"),
        "emotion_level": str(performance.get("emotion_level") or "restrained"),
        "tag_density": str(performance.get("tag_density") or "low"),
        "pause_between_chunks_sec": _float_setting(assembly.get("pause_between_chunks_sec"), default=0.35),
    }


def _direct_segment(segment: ScriptSegment, *, config: dict[str, Any]) -> ScriptSegment:
    spoken_text = _normalize_for_speech(segment.text)
    tts_text = _tts_text(spoken_text, config=config, segment=segment)
    return replace(
        segment,
        metadata={
            **segment.metadata,
            "spoken_text": spoken_text,
            "tts_text": tts_text,
            "voiceover_style": config["style"],
            "voiceover_pace": config["pace"],
            "voiceover_tag_density": config["tag_density"],
        },
    )


def _chunk_plan(script: ScriptPlan, *, config: dict[str, Any]) -> VoiceoverChunkPlan:
    chunks: list[VoiceoverChunk] = []
    pending: list[ScriptSegment] = []
    pending_duration = 0.0
    max_duration = float(config["max_duration_sec"])
    target_duration = float(config["target_duration_sec"])

    for segment in script.segments:
        duration = _segment_duration(segment)
        if pending and pending_duration + duration > max_duration:
            chunks.append(_chunk(len(chunks) + 1, pending, target_duration=target_duration, config=config))
            pending = []
            pending_duration = 0.0
        pending.append(segment)
        pending_duration += duration

    if pending:
        chunks.append(_chunk(len(chunks) + 1, pending, target_duration=target_duration, config=config))

    return VoiceoverChunkPlan(
        chunks=tuple(chunks),
        mode=str(config["mode"]),
        performance_style=str(config["style"]),
        metadata={
            "chunk_count": len(chunks),
            "source": "voiceover_direction_stage",
            "target_duration_sec": target_duration,
            "max_duration_sec": max_duration,
            "elevenlabs_best_practice": {
                "normalize_text_for_speech": True,
                "use_light_audio_tags_for_v3": config["tag_density"] != "none",
                "avoid_excessive_tags": True,
                "chunk_long_narration": True,
            },
        },
    )


def _chunk(index: int, segments: list[ScriptSegment], *, target_duration: float, config: dict[str, Any]) -> VoiceoverChunk:
    spoken = "\n\n".join(str(segment.metadata.get("spoken_text") or segment.text).strip() for segment in segments)
    tts = "\n\n".join(str(segment.metadata.get("tts_text") or segment.text).strip() for segment in segments)
    return VoiceoverChunk(
        chunk_id=f"vo-{index:03d}",
        script_segment_ids=tuple(segment.segment_id for segment in segments),
        scene_ids=tuple(dict.fromkeys(segment.scene_id for segment in segments)),
        spoken_text=spoken,
        tts_text=tts,
        target_duration_sec=min(target_duration, sum(_segment_duration(segment) for segment in segments)),
        tone=str(config["style"]),
        pace=str(config["pace"]),
        pause_after_sec=float(config["pause_between_chunks_sec"]),
        metadata={"segment_count": len(segments)},
    )


def _tts_text(spoken_text: str, *, config: dict[str, Any], segment: ScriptSegment) -> str:
    cleaned = _collapse_whitespace(spoken_text)
    if config["tag_density"] == "none":
        return cleaned
    tag = _delivery_tag(config=config, segment=segment)
    if tag:
        return f"{tag} {cleaned}"
    return cleaned


def _delivery_tag(*, config: dict[str, Any], segment: ScriptSegment) -> str | None:
    if config["tag_density"] not in {"low", "medium"}:
        return None
    text = segment.text.lower()
    if any(word in text for word in ("secret", "vanished", "mystery", "unknown", "hidden")):
        return "[curious]"
    if any(word in text for word in ("but", "however", "then", "suddenly")):
        return "[thoughtful]"
    return None


def _normalize_for_speech(text: str) -> str:
    value = text.strip()
    for abbreviation, replacement in _ABBREVIATIONS.items():
        value = value.replace(abbreviation, replacement)
    value = _MONEY_RE.sub(_money_replacement, value)
    value = _PERCENT_RE.sub(lambda match: f"{_number_to_words(match.group(1))} percent", value)
    value = _YEAR_RE.sub(lambda match: _year_to_words(int(match.group(1))), value)
    value = _NUMBER_RE.sub(lambda match: _number_to_words(match.group(0)), value)
    return _collapse_whitespace(value)


def _money_replacement(match: re.Match[str]) -> str:
    dollars = _number_to_words(match.group(1))
    cents = match.group(2)
    if cents:
        return f"{dollars} dollars and {_number_to_words(cents)} cents"
    return f"{dollars} dollars"


def _number_to_words(value: str) -> str:
    cleaned = value.replace(",", "")
    if "." in cleaned:
        left, right = cleaned.split(".", 1)
        return f"{_int_to_words(int(left))} point {' '.join(_ONES[int(digit)] for digit in right if digit.isdigit())}"
    return _int_to_words(int(cleaned))


def _year_to_words(year: int) -> str:
    if 2000 <= year <= 2009:
        return f"two thousand {_ONES[year - 2000]}" if year > 2000 else "two thousand"
    if 2010 <= year <= 2099:
        return f"twenty {_int_to_words(year - 2000)}"
    first = year // 100
    last = year % 100
    return f"{_int_to_words(first)} {_int_to_words(last)}" if last else f"{_int_to_words(first)} hundred"


def _int_to_words(number: int) -> str:
    if number < 20:
        return _ONES[number]
    if number < 100:
        tens, ones = divmod(number, 10)
        return _TENS[tens] if ones == 0 else f"{_TENS[tens]}-{_ONES[ones]}"
    if number < 1000:
        hundreds, rest = divmod(number, 100)
        return f"{_ONES[hundreds]} hundred" if rest == 0 else f"{_ONES[hundreds]} hundred {_int_to_words(rest)}"
    if number < 1_000_000:
        thousands, rest = divmod(number, 1000)
        return f"{_int_to_words(thousands)} thousand" if rest == 0 else f"{_int_to_words(thousands)} thousand {_int_to_words(rest)}"
    millions, rest = divmod(number, 1_000_000)
    return f"{_int_to_words(millions)} million" if rest == 0 else f"{_int_to_words(millions)} million {_int_to_words(rest)}"


def _segment_duration(segment: ScriptSegment) -> float:
    if segment.estimated_duration_sec is not None:
        return max(1.0, float(segment.estimated_duration_sec))
    text = str(segment.metadata.get("spoken_text") or segment.text)
    return max(3.0, len(text.split()) / 2.6)


def _float_setting(value: object, *, default: float) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            return float(value)
        except ValueError:
            return default
    return default


def _collapse_whitespace(value: str) -> str:
    return " ".join(value.replace("\ufeff", "").split())
