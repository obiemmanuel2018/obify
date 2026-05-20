from __future__ import annotations

import json

from obify.generation.models import AssetType, GenerationJob
from obify.generation.providers.base import ProviderRegistry, ProviderResult


class FakeProvider:
    """Local provider used for exercising generation plumbing in tests."""

    def generate_image(self, job: GenerationJob) -> ProviderResult:
        self._write(job, kind=AssetType.STILL.value)
        return ProviderResult(
            output_path=str(job.output_path),
            provider_job_id=f"fake-{job.scene_id}-still",
        )

    def generate_video(self, job: GenerationJob) -> ProviderResult:
        if job.source_path is not None and not job.source_path.exists():
            raise FileNotFoundError(f"motion source image not found: {job.source_path}")
        self._write(job, kind=AssetType.MOTION.value)
        return ProviderResult(
            output_path=str(job.output_path),
            provider_job_id=f"fake-{job.scene_id}-motion",
        )

    def generate_voiceover(self, job: GenerationJob) -> ProviderResult:
        self._write(job, kind=AssetType.VOICEOVER.value)
        return ProviderResult(
            output_path=str(job.output_path),
            provider_job_id=f"fake-{job.scene_id}-voiceover",
        )

    def generate_music(self, job: GenerationJob) -> ProviderResult:
        self._write(job, kind=AssetType.MUSIC.value)
        return ProviderResult(
            output_path=str(job.output_path),
            provider_job_id=f"fake-{job.scene_id}-music",
        )

    def generate_sound_effect(self, job: GenerationJob) -> ProviderResult:
        self._write(job, kind=AssetType.SFX.value)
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
