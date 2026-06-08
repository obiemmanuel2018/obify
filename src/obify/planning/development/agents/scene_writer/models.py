from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class WrittenScene:
    id: str
    title: str
    duration_target: str | None
    characters: tuple[str, ...]
    voiceover: str | None
    story_beat: str
    voiceover_tts: str | None = None
    voiceover_direction: str | None = None
    purpose: str | None = None
    source_beat_id: str | None = None
    source_anchor: str | None = None
