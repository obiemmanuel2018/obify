from __future__ import annotations

import re

from obify.voiceover.direction.models import PauseCue, VoiceoverDirection


_PAUSE_LINE_RE = re.compile(
    r"^pause(?:\s+after)?\s*:?\s*(?P<target>.*?)(?:\s+|:\s*)(?P<duration>\d+(?:\.\d+)?)\s*s(?:ec(?:ond)?s?)?$",
    re.IGNORECASE,
)


def parse_voiceover_direction(value: str | None) -> VoiceoverDirection:
    if not value or not value.strip():
        return VoiceoverDirection()
    tones: list[str] = []
    pauses: list[PauseCue] = []
    emphasis: list[str] = []
    for raw_line in value.splitlines():
        line = raw_line.strip().strip("-").strip()
        if not line:
            continue
        key, raw_value = _key_value(line)
        if key in {"tone", "tones", "delivery", "emotion", "mood"}:
            tones.extend(_split_values(raw_value))
            continue
        if key in {"emphasis", "emphasize"}:
            emphasis.extend(_split_values(raw_value))
            continue
        pause = _pause_from_line(line)
        if pause:
            pauses.append(pause)
            continue
        tones.extend(_split_values(line))
    return VoiceoverDirection(
        tones=tuple(_dedupe(tones)),
        pauses=tuple(pauses),
        emphasis=tuple(_dedupe(emphasis)),
        raw=value.strip(),
    )


def _key_value(line: str) -> tuple[str | None, str]:
    if ":" not in line:
        return None, line
    key, value = line.split(":", 1)
    key = key.strip().lower()
    value = value.strip()
    return (key or None), value


def _pause_from_line(line: str) -> PauseCue | None:
    match = _PAUSE_LINE_RE.match(line)
    if not match:
        return None
    target = match.group("target").strip()
    duration = float(match.group("duration"))
    return PauseCue(after=target or None, duration_sec=max(0.1, min(duration, 5.0)))


def _split_values(value: str) -> list[str]:
    return [part.strip().lower() for part in re.split(r"[,;]", value) if part.strip()]


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result
