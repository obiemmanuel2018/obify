from __future__ import annotations

import json

from obify.generation.models import AssetType, GenerationJob
from obify.generation.providers.base import (
    ProgressCallback,
    ProviderRegistry,
    ProviderResult,
    emit_progress,
)


class FakeProvider:
    """Local provider used for exercising generation plumbing in tests."""

    def generate_image(
        self,
        job: GenerationJob,
        *,
        progress_callback: ProgressCallback | None = None,
    ) -> ProviderResult:
        _emit_fake_progress(progress_callback, job, "provider_started", stage="writing fixture")
        self._write(job, kind=AssetType.STILL.value)
        _emit_fake_progress(progress_callback, job, "provider_completed", stage="fixture written")
        return ProviderResult(
            output_path=str(job.output_path),
            provider_job_id=f"fake-{job.scene_id}-still",
        )

    def generate_video(
        self,
        job: GenerationJob,
        *,
        progress_callback: ProgressCallback | None = None,
    ) -> ProviderResult:
        if job.source_path is not None and not job.source_path.exists():
            raise FileNotFoundError(f"motion source image not found: {job.source_path}")
        _emit_fake_progress(progress_callback, job, "provider_started", stage="writing fixture")
        self._write(job, kind=job.asset_type.value)
        _emit_fake_progress(progress_callback, job, "provider_completed", stage="fixture written")
        return ProviderResult(
            output_path=str(job.output_path),
            provider_job_id=f"fake-{job.scene_id}-{job.asset_type.value}",
        )

    def generate_voiceover(
        self,
        job: GenerationJob,
        *,
        progress_callback: ProgressCallback | None = None,
    ) -> ProviderResult:
        _emit_fake_progress(progress_callback, job, "provider_started", stage="writing fixture")
        self._write(job, kind=AssetType.VOICEOVER.value)
        _emit_fake_progress(progress_callback, job, "provider_completed", stage="fixture written")
        return ProviderResult(
            output_path=str(job.output_path),
            provider_job_id=f"fake-{job.scene_id}-voiceover",
        )

    def generate_music(
        self,
        job: GenerationJob,
        *,
        progress_callback: ProgressCallback | None = None,
    ) -> ProviderResult:
        _emit_fake_progress(progress_callback, job, "provider_started", stage="writing fixture")
        self._write(job, kind=AssetType.MUSIC.value)
        _emit_fake_progress(progress_callback, job, "provider_completed", stage="fixture written")
        return ProviderResult(
            output_path=str(job.output_path),
            provider_job_id=f"fake-{job.scene_id}-music",
        )

    def generate_sound_effect(
        self,
        job: GenerationJob,
        *,
        progress_callback: ProgressCallback | None = None,
    ) -> ProviderResult:
        _emit_fake_progress(progress_callback, job, "provider_started", stage="writing fixture")
        self._write(job, kind=AssetType.SFX.value)
        _emit_fake_progress(progress_callback, job, "provider_completed", stage="fixture written")
        return ProviderResult(
            output_path=str(job.output_path),
            provider_job_id=f"fake-{job.scene_id}-sfx",
        )

    def _write(self, job: GenerationJob, *, kind: str) -> None:
        job.output_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "asset_type": kind,
            "model": job.model,
            "params": job.params,
            "preset": job.preset,
            "prompt": job.prompt,
            "provider": "fake",
            "scene_id": job.scene_id,
        }
        job.output_path.write_bytes(
            ("obify fake generation\n" + json.dumps(payload, sort_keys=True)).encode("utf-8")
        )


def fake_provider_registry() -> ProviderRegistry:
    provider = FakeProvider()
    registry = ProviderRegistry()
    registry.register_image("fake", provider)
    registry.register_video("fake", provider)
    registry.register_voice("fake", provider)
    registry.register_music("fake", provider)
    registry.register_sfx("fake", provider)
    return registry


def _emit_fake_progress(
    progress_callback: ProgressCallback | None,
    job: GenerationJob,
    event: str,
    *,
    stage: str,
) -> None:
    emit_progress(
        progress_callback,
        {
            "event": event,
            "provider": "fake",
            "asset_type": job.asset_type.value,
            "scene_id": job.scene_id,
            "stage": stage,
        },
    )
