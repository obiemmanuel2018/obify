from __future__ import annotations

import re
from dataclasses import dataclass

from obify.voiceover.direction.models import VoiceoverDirection
from obify.voiceover.direction.parser import parse_voiceover_direction
from obify.voiceover.direction.presets import ELEVENLABS_AUDIO_TAGS

_SENTENCE_END_RE = re.compile(r"[.!?](?:[\"']|\)|\])?(?=\s|$)")


@dataclass(frozen=True)
class CompiledVoiceover:
    text: str
    mode: str
    direction: VoiceoverDirection


def compile_voiceover(
    text: str,
    direction: str | VoiceoverDirection | None,
    *,
    provider: str | None,
    model: str | None,
) -> CompiledVoiceover:
    parsed = (
        direction
        if isinstance(direction, VoiceoverDirection)
        else parse_voiceover_direction(direction)
    )
    if _supports_elevenlabs_audio_tags(provider, model):
        return CompiledVoiceover(
            text=_compile_elevenlabs_audio_tags(text, parsed),
            mode="elevenlabs_audio_tags",
            direction=parsed,
        )
    if parsed.pauses:
        return CompiledVoiceover(
            text=_compile_plain_text_pauses(text, parsed),
            mode="plain_text_pauses",
            direction=parsed,
        )
    return CompiledVoiceover(text=text, mode="plain_text", direction=parsed)


def _supports_elevenlabs_audio_tags(provider: str | None, model: str | None) -> bool:
    if (provider or "").lower() != "elevenlabs":
        return False
    normalized_model = (model or "").lower().replace("-", "_")
    return "v3" in normalized_model or "eleven_v3" in normalized_model


def _compile_elevenlabs_audio_tags(text: str, direction: VoiceoverDirection) -> str:
    output = text.strip()
    tags = [
        ELEVENLABS_AUDIO_TAGS[tone]
        for tone in direction.tones
        if tone in ELEVENLABS_AUDIO_TAGS
    ]
    if tags:
        output = " ".join(f"[{tag}]" for tag in _dedupe(tags)) + " " + output
    for pause in direction.pauses:
        output = _insert_after(output, pause.after, " [pause]")
    for phrase in direction.emphasis:
        output = _emphasize(output, phrase)
    return output


def _compile_plain_text_pauses(text: str, direction: VoiceoverDirection) -> str:
    output = text.strip()
    for pause in direction.pauses:
        output = _insert_after(output, pause.after, "\n\n")
    return output


def _insert_after(text: str, target: str | None, insert: str) -> str:
    if not target:
        return f"{insert.strip()} {text}".strip()
    symbolic_index = _symbolic_target_end(text, target)
    if symbolic_index is not None:
        return text[:symbolic_index] + insert + text[symbolic_index:]
    index = text.find(target)
    if index < 0:
        return text
    end = _extend_to_sentence_punctuation(text, index + len(target))
    return text[:end] + insert + text[end:]


def _extend_to_sentence_punctuation(text: str, index: int) -> int:
    if index >= len(text) or text[index] not in ".!?":
        return index
    index += 1
    while index < len(text) and text[index] in "\"')]":
        index += 1
    return index


def _symbolic_target_end(text: str, target: str) -> int | None:
    normalized = " ".join(target.lower().split())
    matches = list(_SENTENCE_END_RE.finditer(text))
    if not matches:
        return None
    if normalized in {"first sentence", "first line"}:
        return matches[0].end()
    if normalized in {"last sentence", "final sentence", "last line", "final line"}:
        return matches[-1].end()
    return None


def _emphasize(text: str, phrase: str) -> str:
    if not phrase or phrase not in text:
        return text
    return text.replace(phrase, f"[emphasis] {phrase}", 1)


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result
