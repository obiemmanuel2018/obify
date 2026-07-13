"""Configured media-provider adapters.

Provider modules import optional and cross-domain dependencies. Keep this
package lazy so importing one provider, such as Fal video from motion rendering,
does not also initialize OpenAI review or ElevenLabs voice code.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any


_EXPORTS = {
    "ElevenLabsAudioProvider": "obify.generation.providers.elevenlabs",
    "ElevenLabsHttpAudioClient": "obify.generation.providers.elevenlabs",
    "ElevenLabsVoiceoverProvider": "obify.generation.providers.elevenlabs",
    "FalImageProvider": "obify.generation.providers.fal",
    "FalImageProviderError": "obify.generation.providers.fal",
    "FalSdkImageClient": "obify.generation.providers.fal",
    "OpenAIResponsesVisionClient": "obify.generation.providers.openai_vision",
    "OpenAIVisionQualityReviewer": "obify.generation.providers.openai_vision",
}


def __getattr__(name: str) -> Any:
    try:
        module_name = _EXPORTS[name]
    except KeyError as exc:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from exc
    value = getattr(import_module(module_name), name)
    globals()[name] = value
    return value


__all__ = sorted(_EXPORTS)
