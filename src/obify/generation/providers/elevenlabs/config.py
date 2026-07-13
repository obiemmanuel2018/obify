"""Shared ElevenLabs provider configuration."""

from __future__ import annotations

DEFAULT_BASE_URL = "https://api.elevenlabs.io/v1"

DEFAULT_VOICE_SETTINGS = {
    "stability": 0.78,
    "similarity_boost": 0.88,
    "style": 0.0,
    "use_speaker_boost": True,
}
