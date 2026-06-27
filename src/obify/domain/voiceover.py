from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class VoiceoverChunk:
    """A directed narration unit prepared for TTS generation."""

    chunk_id: str
    script_segment_ids: tuple[str, ...]
    scene_ids: tuple[str, ...]
    spoken_text: str
    tts_text: str
    target_duration_sec: float | None = None
    tone: str | None = None
    pace: str | None = None
    pause_after_sec: float = 0.35
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class VoiceoverChunkPlan:
    """Chunked, ElevenLabs-ready narration plan."""

    chunks: tuple[VoiceoverChunk, ...] = ()
    mode: str = "chunked"
    provider_hint: str = "elevenlabs"
    performance_style: str = "cinematic_documentary"
    metadata: dict[str, Any] = field(default_factory=dict)
