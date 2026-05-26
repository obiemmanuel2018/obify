from __future__ import annotations

import json
from base64 import b64encode
from pathlib import Path

import pytest

from obify.core.settings import ElevenLabsProviderSettings, Settings
from obify.generation.errors import NonRetryableProviderError
from obify.generation.models import AssetType, GenerationJob
from obify.generation.providers import build_provider_registry
from obify.generation.providers.elevenlabs import ElevenLabsVoiceProvider


class _FakeHeaders(dict):
    def get(self, key, default=None):
        return super().get(key, default)


class _FakeResponse:
    headers = _FakeHeaders({"request-id": "req-123"})

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps(
            {
                "audio_base64": b64encode(b"audio-bytes").decode("ascii"),
                "normalized_alignment": {
                    "characters": list("Hello."),
                    "character_start_times_seconds": [0, 0.1, 0.2, 0.3, 0.4, 0.5],
                    "character_end_times_seconds": [0.1, 0.2, 0.3, 0.4, 0.5, 0.6],
                },
            }
        ).encode("utf-8")


def test_elevenlabs_provider_writes_audio_and_uses_settings(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["headers"] = dict(request.header_items())
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        captured["timeout"] = timeout
        return _FakeResponse()

    monkeypatch.setattr("obify.generation.providers.elevenlabs.urlopen", fake_urlopen)
    output = tmp_path / "voice.mp3"
    provider = ElevenLabsVoiceProvider(
        ElevenLabsProviderSettings(
            base_url="https://api.example.test",
            voice_id="voice-default",
            model_id="model-default",
        )
    )
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.VOICEOVER,
        output_path=output,
        model="model-job",
        prompt="Hello.",
        params={"voice": "voice-job"},
    )

    result = provider.generate_voiceover(job)

    assert output.read_bytes() == b"audio-bytes"
    assert result.provider_job_id == "req-123"
    assert captured["url"] == "https://api.example.test/v1/text-to-speech/voice-job/with-timestamps"
    assert captured["headers"]["Xi-api-key"] == "test-key"
    assert captured["payload"] == {"text": "Hello.", "model_id": "model-job"}
    assert captured["timeout"] == 120
    assert (tmp_path / "voice.mp3.alignment.json").exists()
    assert result.metadata["alignment"]["characters"] == list("Hello.")


def test_elevenlabs_provider_requires_api_key(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("ELEVENLABS_API_KEY", raising=False)
    provider = ElevenLabsVoiceProvider(ElevenLabsProviderSettings())
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.VOICEOVER,
        output_path=tmp_path / "voice.mp3",
        prompt="Hello.",
    )

    with pytest.raises(NonRetryableProviderError, match="missing API key"):
        provider.generate_voiceover(job)


def test_build_provider_registry_registers_elevenlabs_voice_provider():
    registry = build_provider_registry(Settings(), include_elevenlabs=True)
    job = GenerationJob(
        scene_id="s1",
        asset_type=AssetType.VOICEOVER,
        output_path=Path("voice.mp3"),
        provider="elevenlabs",
        prompt="Hello.",
    )

    assert isinstance(registry.provider_for(job), ElevenLabsVoiceProvider)
