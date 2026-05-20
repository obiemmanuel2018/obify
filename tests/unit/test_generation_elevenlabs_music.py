import json
from pathlib import Path

import pytest

from obify.core.settings import ElevenLabsMusicProviderSettings, load_settings, SettingsError
from obify.generation.models import AssetType, GenerationJob, JobStatus
from obify.generation.providers.elevenlabs import ElevenLabsMusicProvider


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


def test_elevenlabs_music_provider_posts_prompt_and_writes_audio(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    captured = {}

    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["headers"] = dict(request.header_items())
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        captured["timeout"] = timeout
        return _Response(b"mp3-bytes", {"song-id": "song_123"})

    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    monkeypatch.setattr("obify.generation.providers.elevenlabs.urlopen", fake_urlopen)

    output = tmp_path / "assets" / "music" / "bed.mp3"
    job = GenerationJob(
        scene_id="music-01",
        asset_type=AssetType.MUSIC,
        output_path=output,
        provider="elevenlabs_music",
        model="music_v1",
        prompt="warm instrumental documentary bed",
        status=JobStatus.PENDING,
        params={"duration_sec": 12},
    )

    result = ElevenLabsMusicProvider(ElevenLabsMusicProviderSettings()).generate_music(job)

    assert output.read_bytes() == b"mp3-bytes"
    assert result.provider_job_id == "song_123"
    assert captured["url"] == "https://api.elevenlabs.io/v1/music?output_format=mp3_44100_128"
    assert captured["headers"]["Xi-api-key"] == "test-key"
    assert captured["payload"] == {
        "prompt": "warm instrumental documentary bed",
        "model_id": "music_v1",
        "force_instrumental": True,
        "music_length_ms": 12000,
    }


def test_elevenlabs_music_provider_rejects_invalid_duration(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    job = GenerationJob(
        scene_id="music-01",
        asset_type=AssetType.MUSIC,
        output_path=tmp_path / "bed.mp3",
        provider="elevenlabs_music",
        prompt="short bed",
        status=JobStatus.PENDING,
        params={"duration_sec": 1},
    )

    with pytest.raises(Exception, match="between 3 and 600 seconds"):
        ElevenLabsMusicProvider(ElevenLabsMusicProviderSettings()).generate_music(job)


def test_elevenlabs_music_provider_rejects_seed_with_prompt(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-key")
    job = GenerationJob(
        scene_id="music-01",
        asset_type=AssetType.MUSIC,
        output_path=tmp_path / "bed.mp3",
        provider="elevenlabs_music",
        prompt="warm bed",
        status=JobStatus.PENDING,
        params={"seed": 123},
    )

    with pytest.raises(Exception, match="does not support seed"):
        ElevenLabsMusicProvider(ElevenLabsMusicProviderSettings()).generate_music(job)


def test_settings_loads_elevenlabs_music_provider(tmp_path: Path):
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        """
generation:
  providers:
    elevenlabs_music:
      api_key_env: CUSTOM_ELEVENLABS_KEY
      base_url: https://example.test
      model_id: music_v1
      output_format: mp3_44100_192
      force_instrumental: false
""",
        encoding="utf-8",
    )

    settings = load_settings(settings_path)

    music = settings.generation.providers.elevenlabs_music
    assert music.api_key_env == "CUSTOM_ELEVENLABS_KEY"
    assert music.base_url == "https://example.test"
    assert music.model_id == "music_v1"
    assert music.output_format == "mp3_44100_192"
    assert music.force_instrumental is False


def test_settings_rejects_unknown_elevenlabs_music_key(tmp_path: Path):
    settings_path = tmp_path / "settings.yaml"
    settings_path.write_text(
        """
generation:
  providers:
    elevenlabs_music:
      unsupported: true
""",
        encoding="utf-8",
    )

    with pytest.raises(SettingsError, match="elevenlabs_music contains unsupported key"):
        load_settings(settings_path)
