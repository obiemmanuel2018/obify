from __future__ import annotations

import re
from dataclasses import dataclass


_TAG_RE = re.compile(r"\[([^\[\]]+)\]")
_BRACKET_RE = re.compile(r"[\[\]]")
_WORD_RE = re.compile(r"[a-z0-9]+(?:'[a-z0-9]+)?")

_BANNED_TAGS = {
    "applause",
    "audience applause",
    "clap",
    "clapping",
    "footsteps",
    "gunshot",
    "music",
    "pacing",
    "shot",
    "sfx",
    "standing",
    "walking",
}
_BANNED_TAG_WORDS = {
    "applause",
    "clap",
    "clapping",
    "footstep",
    "footsteps",
    "gunshot",
    "music",
    "pacing",
    "standing",
    "walking",
}


@dataclass(frozen=True)
class VoiceoverTtsValidationResult:
    ok: bool
    reason: str | None = None


def validate_voiceover_tts_text(
    *,
    voiceover: str | None,
    tts_text: str | None,
) -> VoiceoverTtsValidationResult:
    if not tts_text or not tts_text.strip():
        return VoiceoverTtsValidationResult(False, "voiceover_tts is empty")
    if not voiceover or not voiceover.strip():
        return VoiceoverTtsValidationResult(False, "voiceover_tts requires clean voiceover text")
    if _has_unmatched_brackets(tts_text):
        return VoiceoverTtsValidationResult(False, "voiceover_tts has unmatched square brackets")
    banned = _banned_tags(tts_text)
    if banned:
        return VoiceoverTtsValidationResult(
            False,
            f"voiceover_tts uses non-vocal tag [{banned[0]}]",
        )
    clean_words = _normalized_words(voiceover)
    tts_words = _normalized_words(_strip_tags(tts_text))
    if clean_words != tts_words:
        return VoiceoverTtsValidationResult(
            False,
            "voiceover_tts changes the clean voiceover words",
        )
    return VoiceoverTtsValidationResult(True)


def _has_unmatched_brackets(value: str) -> bool:
    without_tags = _TAG_RE.sub("", value)
    return bool(_BRACKET_RE.search(without_tags))


def _banned_tags(value: str) -> list[str]:
    banned: list[str] = []
    for match in _TAG_RE.finditer(value):
        tag = " ".join(match.group(1).strip().lower().split())
        words = set(_WORD_RE.findall(tag))
        if tag in _BANNED_TAGS or words & _BANNED_TAG_WORDS:
            banned.append(tag)
    return banned


def _strip_tags(value: str) -> str:
    return _TAG_RE.sub(" ", value)


def _normalized_words(value: str) -> tuple[str, ...]:
    normalized = value.lower().replace("...", " ")
    return tuple(_WORD_RE.findall(normalized))
