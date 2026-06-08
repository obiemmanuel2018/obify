from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from obify.generation.models import AssetType, GenerationJob


@dataclass(frozen=True)
class ProviderResult:
    output_path: str
    provider_job_id: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


ProgressCallback = Callable[[dict[str, Any]], None]


class ImageProvider(Protocol):
    def generate_image(
        self,
        job: GenerationJob,
        *,
        progress_callback: ProgressCallback | None = None,
    ) -> ProviderResult:
        ...


class ImageToVideoProvider(Protocol):
    def generate_video(
        self,
        job: GenerationJob,
        *,
        progress_callback: ProgressCallback | None = None,
    ) -> ProviderResult:
        ...


class VoiceProvider(Protocol):
    def generate_voiceover(
        self,
        job: GenerationJob,
        *,
        progress_callback: ProgressCallback | None = None,
    ) -> ProviderResult:
        ...


class MusicProvider(Protocol):
    def generate_music(
        self,
        job: GenerationJob,
        *,
        progress_callback: ProgressCallback | None = None,
    ) -> ProviderResult:
        ...


class SoundEffectProvider(Protocol):
    def generate_sound_effect(
        self,
        job: GenerationJob,
        *,
        progress_callback: ProgressCallback | None = None,
    ) -> ProviderResult:
        ...


class ProviderRegistry:
    def __init__(self) -> None:
        self._image: dict[str, ImageProvider] = {}
        self._video: dict[str, ImageToVideoProvider] = {}
        self._voice: dict[str, VoiceProvider] = {}
        self._music: dict[str, MusicProvider] = {}
        self._sfx: dict[str, SoundEffectProvider] = {}

    def register_image(self, name: str, provider: ImageProvider) -> None:
        self._image[_normalise_name(name)] = provider

    def register_video(self, name: str, provider: ImageToVideoProvider) -> None:
        self._video[_normalise_name(name)] = provider

    def register_voice(self, name: str, provider: VoiceProvider) -> None:
        self._voice[_normalise_name(name)] = provider

    def register_music(self, name: str, provider: MusicProvider) -> None:
        self._music[_normalise_name(name)] = provider

    def register_sfx(self, name: str, provider: SoundEffectProvider) -> None:
        self._sfx[_normalise_name(name)] = provider

    def provider_for(self, job: GenerationJob, *, override: str | None = None):
        name = _normalise_name(override or job.provider)
        if not name:
            raise KeyError(f"generation job has no provider: {job.scene_id}/{job.asset_type.value}")

        providers = {
            AssetType.STILL: self._image,
            AssetType.MOTION: self._video,
            AssetType.VIDEO: self._video,
            AssetType.VOICEOVER: self._voice,
            AssetType.MUSIC: self._music,
            AssetType.SFX: self._sfx,
        }[job.asset_type]
        try:
            return providers[name]
        except KeyError as exc:
            raise KeyError(
                f"provider {name!r} is not registered for {job.asset_type.value}"
            ) from exc


def _normalise_name(name: str | None) -> str:
    return name.strip().lower() if name else ""


def emit_progress(
    progress_callback: ProgressCallback | None,
    payload: dict[str, Any],
) -> None:
    if progress_callback is None:
        return
    try:
        progress_callback(payload)
    except Exception:
        pass
