"""Unit tests for obify.core.transcription.

All tests mock the whisper module so no real model is loaded.
"""
from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Autouse fixture: reset module-level model cache between tests
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _reset_model_cache():
    """Clear _MODEL_CACHE before every test so model state doesn't leak."""
    import obify.core.transcription as t
    t._MODEL_CACHE.clear()
    yield
    t._MODEL_CACHE.clear()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_fake_whisper(segments: list[dict]) -> types.ModuleType:
    """Return a fake whisper module whose load_model().transcribe() returns segments."""
    fake = types.ModuleType("whisper")
    model = MagicMock()
    model.transcribe.return_value = {"segments": segments}
    fake.load_model = MagicMock(return_value=model)
    return fake


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestTranscribe:

    def test_returns_segments_list(self, tmp_path: Path):
        """transcribe() returns a list of segment dicts with start/end/text."""
        audio = tmp_path / "vo.mp3"
        audio.write_bytes(b"fake-audio-bytes")

        fake_whisper = _make_fake_whisper([
            {"start": 0.0, "end": 1.5, "text": "Hello world"},
        ])

        with patch.dict(sys.modules, {"whisper": fake_whisper}):
            from obify.core.transcription import transcribe
            result = transcribe(audio)

        assert isinstance(result, list)
        assert result[0]["text"] == "Hello world"

    def test_cache_written_on_first_call(self, tmp_path: Path):
        """After transcribe(), a <audio>.transcription.json file is created."""
        audio = tmp_path / "vo.mp3"
        audio.write_bytes(b"fake-audio-bytes")

        fake_whisper = _make_fake_whisper([
            {"start": 0.0, "end": 2.0, "text": "Cached segment"},
        ])

        with patch.dict(sys.modules, {"whisper": fake_whisper}):
            from obify.core.transcription import transcribe
            transcribe(audio)

        cache_file = tmp_path / "vo.mp3.transcription.json"
        assert cache_file.exists()
        data = json.loads(cache_file.read_text())
        assert data["segments"][0]["text"] == "Cached segment"

    def test_cache_hit_skips_model(self, tmp_path: Path):
        """Second call with unchanged audio reads from cache, model not called again."""
        audio = tmp_path / "vo.mp3"
        audio.write_bytes(b"fake-audio-bytes")

        fake_whisper = _make_fake_whisper([
            {"start": 0.0, "end": 1.0, "text": "From model"},
        ])

        with patch.dict(sys.modules, {"whisper": fake_whisper}):
            from obify.core.transcription import transcribe
            transcribe(audio)  # first call — writes cache
            transcribe(audio)  # second call — should use cache

        # load_model called only once; model.transcribe called only once
        assert fake_whisper.load_model.call_count == 1
        assert fake_whisper.load_model.return_value.transcribe.call_count == 1

    def test_cache_invalidated_when_file_changes(self, tmp_path: Path):
        """Changing audio bytes after first call causes a fresh transcription."""
        audio = tmp_path / "vo.mp3"
        audio.write_bytes(b"version-one")

        fake_whisper = _make_fake_whisper([
            {"start": 0.0, "end": 1.0, "text": "v1"},
        ])

        with patch.dict(sys.modules, {"whisper": fake_whisper}):
            from obify.core.transcription import transcribe
            transcribe(audio)

        # Mutate the file
        audio.write_bytes(b"version-two")
        fake_whisper.load_model.return_value.transcribe.return_value = {
            "segments": [{"start": 0.0, "end": 1.0, "text": "v2"}]
        }

        with patch.dict(sys.modules, {"whisper": fake_whisper}):
            result = transcribe(audio)

        assert result[0]["text"] == "v2"
        assert fake_whisper.load_model.return_value.transcribe.call_count == 2

    def test_force_bypasses_cache(self, tmp_path: Path):
        """force=True re-runs transcription even when valid cache exists."""
        audio = tmp_path / "vo.mp3"
        audio.write_bytes(b"audio")

        fake_whisper = _make_fake_whisper([
            {"start": 0.0, "end": 1.0, "text": "original"},
        ])

        with patch.dict(sys.modules, {"whisper": fake_whisper}):
            from obify.core.transcription import transcribe
            transcribe(audio)          # writes cache
            transcribe(audio, force=True)  # must call model again

        assert fake_whisper.load_model.return_value.transcribe.call_count == 2
