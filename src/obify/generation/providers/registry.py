from __future__ import annotations

from obify.core.settings import Settings
from obify.generation.providers.base import ProviderRegistry
from obify.generation.providers.elevenlabs import ElevenLabsVoiceProvider
from obify.generation.providers.fake import FakeProvider


def build_provider_registry(
    settings: Settings,
    *,
    include_fake: bool = False,
    include_elevenlabs: bool = False,
) -> ProviderRegistry:
    registry = ProviderRegistry()
    if include_fake:
        fake = FakeProvider()
        registry.register_image("fake", fake)
        registry.register_video("fake", fake)
        registry.register_voice("fake", fake)
    if include_elevenlabs:
        registry.register_voice(
            "elevenlabs",
            ElevenLabsVoiceProvider(settings.generation.providers.elevenlabs),
        )
    return registry
