"""ElevenLabs generation providers.

This package owns all ElevenLabs-facing provider code for narration, forced
alignment, music, sound effects, and voice-direction tag guidance.
"""

from __future__ import annotations

from .audio import (
    AudioKind,
    ElevenLabsAudioClient,
    ElevenLabsAudioProvider,
    ElevenLabsHttpAudioClient,
    _instrumental_music_prompt,
    _request_for,
)
from .config import DEFAULT_BASE_URL, DEFAULT_VOICE_SETTINGS
from .errors import ElevenLabsAudioProviderError, ElevenLabsError, ElevenLabsProviderError
from .tags import ELEVENLABS_V3_TAG_GUIDE, elevenlabs_v3_tag_guide_for_agent
from .voice import (
    ElevenLabsHttpVoiceClient,
    ElevenLabsVoiceClient,
    ElevenLabsVoiceoverProvider,
    _compact_forced_alignment,
    _probe_duration,
    _voiceover_text,
    _write_alignment_sidecar,
)

__all__ = [
    "AudioKind",
    "DEFAULT_BASE_URL",
    "DEFAULT_VOICE_SETTINGS",
    "ELEVENLABS_V3_TAG_GUIDE",
    "ElevenLabsAudioClient",
    "ElevenLabsAudioProvider",
    "ElevenLabsAudioProviderError",
    "ElevenLabsError",
    "ElevenLabsHttpAudioClient",
    "ElevenLabsHttpVoiceClient",
    "ElevenLabsProviderError",
    "ElevenLabsVoiceClient",
    "ElevenLabsVoiceoverProvider",
    "_compact_forced_alignment",
    "_instrumental_music_prompt",
    "_probe_duration",
    "_request_for",
    "_voiceover_text",
    "_write_alignment_sidecar",
    "elevenlabs_v3_tag_guide_for_agent",
]
