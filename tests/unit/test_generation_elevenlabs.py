from __future__ import annotations

import json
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
    def __init__(self, payload, *, headers=None, binary=False):
        self.payload = payload
        self.headers = _FakeHeaders(headers or {"request-id": "req-123"})
        self.binary = binary

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        if self.binary:
            return self.payload
        return json.dumps(self.payload).encode("utf-8")


def test_elevenlabs_provider_writes_audio_and_uses_settings(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    captured = {}

    def fake_urlopen(request, timeout):
        calls = captured.setdefault("calls", [])
        call = {
            "url": request.full_url,
            "headers": dict(request.header_items()),
            "data": request.data,
            "timeout": timeout,
        }
        calls.append(call)
        if request.full_url.endswith("/forced-alignment"):
            return _FakeResponse(
                {
                    "words": [
                        {"text": "Hello.", "start": 0.0, "end": 0.5, "loss": 0.01}
                    ],
                    "loss": 0.01,
                },
                headers={"request-id": "align-123"},
            )
        call["payload"] = json.loads(request.data.decode("utf-8"))
        return _FakeResponse(b"audio-bytes", binary=True)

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
    tts_call, alignment_call = captured["calls"]
    assert tts_call["url"] == "https://api.example.test/v1/text-to-speech/voice-job"
    assert tts_call["headers"]["Xi-api-key"] == "test-key"
    assert tts_call["headers"]["Accept"] == "audio/mpeg"
    assert tts_call["payload"] == {"text": "Hello.", "model_id": "model-job"}
    assert tts_call["timeout"] == 120
    assert alignment_call["url"] == "https://api.example.test/v1/forced-alignment"
    assert alignment_call["headers"]["Xi-api-key"] == "test-key"
    assert b'name="text"\r\n\r\nHello.' in alignment_call["data"]
    assert b'name="file"; filename="voice.mp3"' in alignment_call["data"]
    assert (tmp_path / "voice.mp3.alignment.json").exists()
    sidecar = json.loads((tmp_path / "voice.mp3.alignment.json").read_text(encoding="utf-8"))
    assert sidecar["forced_alignment"]["words"][0]["text"] == "Hello."
    assert "alignment" not in result.metadata
    assert result.metadata["forced_alignment"]["words"][0]["text"] == "Hello."
    assert result.metadata["alignment_source"] == "elevenlabs_forced_alignment"


def test_elevenlabs_provider_sends_voiceover_context(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    captured = {}

    def fake_urlopen(request, timeout):
        calls = captured.setdefault("calls", [])
        call = {"url": request.full_url, "data": request.data}
        calls.append(call)
        if request.full_url.endswith("/forced-alignment"):
            return _FakeResponse(
                {"words": [{"text": "Middle.", "start": 0.0, "end": 0.5}]}
            )
        call["payload"] = json.loads(request.data.decode("utf-8"))
        return _FakeResponse(b"audio-bytes", binary=True)

    monkeypatch.setattr("obify.generation.providers.elevenlabs.urlopen", fake_urlopen)
    provider = ElevenLabsVoiceProvider(
        ElevenLabsProviderSettings(
            base_url="https://api.example.test",
            model_id="eleven_multilingual_v2",
        )
    )
    job = GenerationJob(
        scene_id="s2",
        asset_type=AssetType.VOICEOVER,
        output_path=tmp_path / "voice.mp3",
        prompt="Middle.",
        params={
            "previous_text": "Before.",
            "next_text": "After.",
        },
    )

    provider.generate_voiceover(job)

    assert captured["calls"][0]["payload"] == {
        "text": "Middle.",
        "model_id": "eleven_multilingual_v2",
        "previous_text": "Before.",
        "next_text": "After.",
    }


@pytest.mark.parametrize("model_id", ["eleven_v3", "eleven_text_to_sound_v2"])
def test_elevenlabs_provider_omits_voiceover_context_for_unsupported_models(
    monkeypatch,
    tmp_path: Path,
    model_id: str,
):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    captured = {}

    def fake_urlopen(request, timeout):
        del timeout
        calls = captured.setdefault("calls", [])
        call = {"url": request.full_url, "data": request.data}
        calls.append(call)
        if request.full_url.endswith("/forced-alignment"):
            return _FakeResponse(
                {"words": [{"text": "Middle.", "start": 0.0, "end": 0.5}]}
            )
        call["payload"] = json.loads(request.data.decode("utf-8"))
        return _FakeResponse(b"audio-bytes", binary=True)

    monkeypatch.setattr("obify.generation.providers.elevenlabs.urlopen", fake_urlopen)
    provider = ElevenLabsVoiceProvider(
        ElevenLabsProviderSettings(base_url="https://api.example.test")
    )
    job = GenerationJob(
        scene_id="s2",
        asset_type=AssetType.VOICEOVER,
        output_path=tmp_path / "voice.mp3",
        model=model_id,
        prompt="Middle.",
        params={
            "previous_text": "Before.",
            "next_text": "After.",
        },
    )

    provider.generate_voiceover(job)

    assert captured["calls"][0]["payload"] == {
        "text": "Middle.",
        "model_id": model_id,
    }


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
