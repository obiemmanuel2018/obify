from __future__ import annotations

from obify.core.settings import Settings
from obify.generation.providers.base import ProviderRegistry
from obify.generation.providers.depthflow import DepthFlowMotionProvider
from obify.generation.providers.elevenlabs import (
    ElevenLabsMusicProvider,
    ElevenLabsSoundEffectsProvider,
    ElevenLabsVoiceProvider,
)
from obify.generation.providers.fal import FalImageProvider
from obify.generation.providers.fake import FakeProvider


def build_provider_registry(
    settings: Settings,
    *,
    include_fake: bool = False,
    include_elevenlabs: bool = False,
    include_elevenlabs_music: bool = False,
    include_elevenlabs_sfx: bool = False,
    include_fal: bool = False,
    include_depthflow: bool = False,
) -> ProviderRegistry:
    registry = ProviderRegistry()
    if include_fake:
        fake = FakeProvider()
        registry.register_image("fake", fake)
        registry.register_video("fake", fake)
        registry.register_voice("fake", fake)
        registry.register_music("fake", fake)
        registry.register_sfx("fake", fake)
    if include_elevenlabs:
        registry.register_voice(
            "elevenlabs",
            ElevenLabsVoiceProvider(settings.generation.providers.elevenlabs),
        )
    if include_elevenlabs_music:
        registry.register_music(
            "elevenlabs_music",
            ElevenLabsMusicProvider(settings.generation.providers.elevenlabs_music),
        )
    if include_elevenlabs_sfx:
        registry.register_sfx(
            "elevenlabs_sfx",
            ElevenLabsSoundEffectsProvider(settings.generation.providers.elevenlabs_sfx),
        )
    if include_fal:
        fal = FalImageProvider(settings.generation.providers.fal)
        registry.register_image(
            "fal",
            fal,
        )
        registry.register_video(
            "fal",
            fal,
        )
    if include_depthflow:
        registry.register_video(
            "depthflow",
            DepthFlowMotionProvider(settings.generation.providers.depthflow),
        )
    return registry
