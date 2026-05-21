from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PauseCue:
    after: str | None
    duration_sec: float


@dataclass(frozen=True)
class VoiceoverDirection:
    tones: tuple[str, ...] = ()
    pauses: tuple[PauseCue, ...] = ()
    emphasis: tuple[str, ...] = ()
    raw: str | None = None
