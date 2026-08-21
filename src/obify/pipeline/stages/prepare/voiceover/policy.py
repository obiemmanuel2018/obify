from __future__ import annotations

from obify.domain import VoiceoverProcessingPolicy


MIN_VOICEOVER_SPEED = 0.90
MAX_VOICEOVER_SPEED = 1.15


class VoiceoverConfigurationError(ValueError):
    """Raised when creator-facing voiceover processing settings are invalid."""


def voiceover_processing_policy(settings: dict) -> VoiceoverProcessingPolicy:
    voiceover = settings.get("voiceover")
    if voiceover is None:
        return VoiceoverProcessingPolicy()
    if not isinstance(voiceover, dict):
        raise VoiceoverConfigurationError("voiceover must be a mapping")
    raw = voiceover.get("speed_multiplier", 1.0)
    if isinstance(raw, bool):
        raise VoiceoverConfigurationError("voiceover.speed_multiplier must be a number")
    try:
        speed = float(raw)
    except (TypeError, ValueError) as exc:
        raise VoiceoverConfigurationError(
            "voiceover.speed_multiplier must be a number"
        ) from exc
    if not MIN_VOICEOVER_SPEED <= speed <= MAX_VOICEOVER_SPEED:
        raise VoiceoverConfigurationError(
            "voiceover.speed_multiplier must be between 0.90 and 1.15"
        )
    return VoiceoverProcessingPolicy(speed_multiplier=speed)
