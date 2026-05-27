import json
from pathlib import Path

import pytest

from obify.core.settings import ElevenLabsSoundEffectsProviderSettings, load_settings
from obify.generation.models import AssetType, GenerationJob, JobStatus
from obify.generation.providers.elevenlabs import (
    ELEVENLABS_SFX_MAX_TEXT_CHARS,
    ElevenLabsSoundEffectsProvider,
)


class _Response:
    def __init__(self, body: bytes, headers: dict[str, str] | None = None) -> None:
        self._body = body
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def read(self) -> bytes:
        return self._body


def test_elevenlabs_sfx_provider_posts_prompt_and_writes_audio(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["headers"] = dict(request.header_items())
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        captured["timeout"] = timeout
        return _Response(b"mp3-bytes", {"request-id": "req_123", "character-cost": "60"})

    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    monkeypatch.setattr("obify.generation.providers.elevenlabs.urlopen", fake_urlopen)

    output = tmp_path / "assets" / "sfx" / "impact.mp3"
    job = GenerationJob(
        scene_id="sfx-01",
        asset_type=AssetType.SFX,
        output_path=output,
        provider="elevenlabs_sfx",
        model="eleven_text_to_sound_v2",
        prompt="cinematic impact braam",
        status=JobStatus.PENDING,
        params={"duration_sec": 2.5, "loop": False, "prompt_influence": 0.45},
    )

    result = ElevenLabsSoundEffectsProvider(
        ElevenLabsSoundEffectsProviderSettings()
    ).generate_sound_effect(job)

    assert output.read_bytes() == b"mp3-bytes"
    assert result.provider_job_id == "req_123"
    assert captured["url"] == (
        "https://api.elevenlabs.io/v1/sound-generation?output_format=mp3_44100_128"
    )
    assert captured["headers"]["Xi-api-key"] == "test-key"
    assert captured["payload"] == {
        "text": "cinematic impact braam",
        "model_id": "eleven_text_to_sound_v2",
        "loop": False,
        "prompt_influence": 0.45,
        "duration_seconds": 2.5,
    }


def test_elevenlabs_sfx_provider_compacts_prompt_to_api_limit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    captured = {}

    def fake_urlopen(request, timeout):
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return _Response(b"mp3-bytes", {"request-id": "req_123"})

    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    monkeypatch.setattr("obify.generation.providers.elevenlabs.urlopen", fake_urlopen)

    long_prompt = " ".join(
        [
            "Two thin dry hardwood sticks, each approximately three feet long,",
            "scraping and knocking in a restrained cinematic foreground texture.",
        ]
        * 10
    )
    job = GenerationJob(
        scene_id="sfx-01",
        asset_type=AssetType.SFX,
        output_path=tmp_path / "assets" / "sfx" / "sticks.mp3",
        provider="elevenlabs_sfx",
        model="eleven_text_to_sound_v2",
        prompt=long_prompt,
        status=JobStatus.PENDING,
        params={"duration_sec": 2.5},
    )

    ElevenLabsSoundEffectsProvider(
        ElevenLabsSoundEffectsProviderSettings()
    ).generate_sound_effect(job)

    text = captured["payload"]["text"]
    assert len(text) <= ELEVENLABS_SFX_MAX_TEXT_CHARS
    assert text.startswith("Two thin dry hardwood sticks")
    assert text.endswith("...")


def test_elevenlabs_sfx_provider_rejects_invalid_duration(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    job = GenerationJob(
        scene_id="sfx-01",
        asset_type=AssetType.SFX,
        output_path=tmp_path / "impact.mp3",
        provider="elevenlabs_sfx",
        prompt="impact",
        status=JobStatus.PENDING,
        params={"duration_sec": 31},
    )

    with pytest.raises(Exception, match="between 0.5 and 30 seconds"):
        ElevenLabsSoundEffectsProvider(
            ElevenLabsSoundEffectsProviderSettings()
        ).generate_sound_effect(job)


def test_settings_loads_elevenlabs_sfx_provider(tmp_path: Path):
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        """
generation:
  providers:
    elevenlabs_sfx:
      api_key_env: CUSTOM_ELEVENLABS_KEY
      base_url: https://example.test
      model_id: eleven_text_to_sound_v2
      output_format: mp3_44100_192
      prompt_influence: 0.6
""",
        encoding="utf-8",
    )

    settings = load_settings(settings_path)

    sfx = settings.generation.providers.elevenlabs_sfx
    assert sfx.api_key_env == "CUSTOM_ELEVENLABS_KEY"
    assert sfx.base_url == "https://example.test"
    assert sfx.model_id == "eleven_text_to_sound_v2"
    assert sfx.output_format == "mp3_44100_192"
    assert sfx.prompt_influence == 0.6
