"""Exception types for ElevenLabs providers."""

from __future__ import annotations


class ElevenLabsError(RuntimeError):
    """Base error for ElevenLabs provider failures."""


class ElevenLabsProviderError(ElevenLabsError):
    """Raised when narration cannot be generated and measured reliably."""


class ElevenLabsAudioProviderError(ElevenLabsError):
    """Raised when a requested music or SFX asset cannot be generated."""
