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

def _fake_whisper_result():
    """Realistic Whisper output dict with segment-level words list."""
    return {
        "text": "Egypt the fourteenth century",
        "segments": [
            {
                "start": 0.0, "end": 3.0,
                "text": " Egypt the fourteenth century",
                "words": [
                    {"word": " Egypt", "start": 0.0, "end": 0.4, "probability": 0.9},
                    {"word": " the", "start": 0.4, "end": 0.6, "probability": 0.9},
                    {"word": " fourteenth", "start": 0.6, "end": 1.4, "probability": 0.9},
                    {"word": " century", "start": 1.4, "end": 2.1, "probability": 0.9},
                ],
            },
        ],
    }


def _make_fake_whisper_module(result: dict) -> types.ModuleType:
    """Return a fake whisper module whose load_model().transcribe() returns result."""
    fake = types.ModuleType("whisper")
    model = MagicMock()
    model.transcribe.return_value = result
    fake.load_model = MagicMock(return_value=model)
    return fake


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestTranscribe:

    def test_returns_segments_list(self, tmp_path: Path):
        """transcribe() returns a Transcription with word-level start/end/text."""
        from obify.core.transcription import Transcription

        audio = tmp_path / "vo.mp3"
        audio.write_bytes(b"fake-audio-bytes")

        fake_whisper = _make_fake_whisper_module(_fake_whisper_result())

        with patch.dict(sys.modules, {"whisper": fake_whisper}):
            from obify.core.transcription import transcribe
            result = transcribe(audio)

        assert isinstance(result, Transcription)
        assert len(result.words) == 4
        assert result.words[0].start == pytest.approx(0.0)
        assert result.words[0].text == "Egypt"  # leading space stripped

    def test_whisper_called_with_word_timestamps(self, tmp_path: Path):
        """transcribe() must call model.transcribe(..., word_timestamps=True)."""
        audio = tmp_path / "vo.mp3"
        audio.write_bytes(b"fake-audio-bytes")

        fake_whisper = _make_fake_whisper_module(_fake_whisper_result())

        with patch.dict(sys.modules, {"whisper": fake_whisper}):
            from obify.core.transcription import transcribe
            transcribe(audio)

        model = fake_whisper.load_model.return_value
        model.transcribe.assert_called_once_with(str(audio), word_timestamps=True)

    def test_cache_written_on_first_call(self, tmp_path: Path):
        """After transcribe(), a <audio>.transcription.json file is created with word data."""
        audio = tmp_path / "vo.mp3"
        audio.write_bytes(b"fake-audio-bytes")

        fake_whisper = _make_fake_whisper_module(_fake_whisper_result())

        with patch.dict(sys.modules, {"whisper": fake_whisper}):
            from obify.core.transcription import transcribe
            transcribe(audio)

        cache_file = tmp_path / "vo.mp3.transcription.json"
        assert cache_file.exists()
        data = json.loads(cache_file.read_text())
        assert "words" in data
        assert data["words"][0]["text"] == "Egypt"
        assert data["words"][0]["start"] == pytest.approx(0.0)
        assert data["words"][2]["text"] == "fourteenth"

    def test_cache_hit_skips_model(self, tmp_path: Path):
        """Second call with unchanged audio reads from cache, model not called again."""
        audio = tmp_path / "vo.mp3"
        audio.write_bytes(b"fake-audio-bytes")

        fake_whisper = _make_fake_whisper_module(_fake_whisper_result())

        with patch.dict(sys.modules, {"whisper": fake_whisper}):
            from obify.core.transcription import transcribe
            transcribe(audio)  # first call — writes cache
            transcribe(audio)  # second call — should use cache

        # load_model called only once; model.transcribe called only once
        assert fake_whisper.load_model.call_count == 1
        assert fake_whisper.load_model.return_value.transcribe.call_count == 1

    def test_cache_invalidated_when_file_changes(self, tmp_path: Path):
        """Changing audio bytes after first call causes a fresh transcription."""
        from obify.core.transcription import Transcription

        audio = tmp_path / "vo.mp3"
        audio.write_bytes(b"version-one")

        result_v2 = {
            "text": "new content",
            "segments": [
                {
                    "start": 0.0, "end": 1.0,
                    "text": " new content",
                    "words": [
                        {"word": " new", "start": 0.0, "end": 0.5, "probability": 0.9},
                        {"word": " content", "start": 0.5, "end": 1.0, "probability": 0.9},
                    ],
                }
            ],
        }

        fake_whisper = _make_fake_whisper_module(_fake_whisper_result())

        with patch.dict(sys.modules, {"whisper": fake_whisper}):
            from obify.core.transcription import transcribe
            transcribe(audio)

        # Mutate the file
        audio.write_bytes(b"version-two")
        fake_whisper.load_model.return_value.transcribe.return_value = result_v2

        with patch.dict(sys.modules, {"whisper": fake_whisper}):
            result = transcribe(audio)

        assert isinstance(result, Transcription)
        assert result.words[0].text == "new"
        assert fake_whisper.load_model.return_value.transcribe.call_count == 2

    def test_force_bypasses_cache(self, tmp_path: Path):
        """force=True re-runs transcription even when valid cache exists."""
        audio = tmp_path / "vo.mp3"
        audio.write_bytes(b"audio")

        fake_whisper = _make_fake_whisper_module(_fake_whisper_result())

        with patch.dict(sys.modules, {"whisper": fake_whisper}):
            from obify.core.transcription import transcribe
            transcribe(audio)          # writes cache
            transcribe(audio, force=True)  # must call model again

        assert fake_whisper.load_model.return_value.transcribe.call_count == 2

    def test_transcribe_output_works_with_find_cue(self, tmp_path: Path):
        """Integration test: transcribe()'s output is consumable by find_cue()."""
        audio = tmp_path / "vo.mp3"
        audio.write_bytes(b"fake")

        fake_model = MagicMock()
        fake_model.transcribe.return_value = _fake_whisper_result()

        with patch("obify.core.transcription._load_model", return_value=fake_model):
            from obify.core.transcription import transcribe
            result = transcribe(audio)

        from obify.core.cue_align import find_cue
        assert find_cue(result, "Egypt") == pytest.approx(0.0)
        assert find_cue(result, "fourteenth century") == pytest.approx(0.6)
