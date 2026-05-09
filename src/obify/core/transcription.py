"""Whisper transcription with file-hash-keyed JSON caching.

Design decisions
----------------
* The ``import whisper`` is **lazy** — it only happens inside ``_load_model()``.
  This means ``import obify.core.transcription`` succeeds even when the
  ``openai-whisper`` package is not installed (important for CI and tests that
  mock whisper).
* Results are cached next to the audio file as ``<audio>.transcription.json``.
  The cache entry records the SHA-256 hash of the audio file so that any change
  to the file bytes automatically invalidates the cache.
* A module-level ``_MODEL_CACHE`` dict holds the loaded Whisper model between
  calls in the same process so it is not reloaded on every call.

Data types
----------
``Word`` and ``Transcription`` are plain dataclasses used by downstream modules
(e.g. ``obify.core.cue_align``) to work with word-level timing data without
coupling to the raw Whisper dict format.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from obify.core.hashing import file_sha256


# ---------------------------------------------------------------------------
# Public data types
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Word:
    """A single transcribed word with its start and end timestamps."""

    start: float
    end: float
    text: str


@dataclass(frozen=True)
class Transcription:
    """An ordered sequence of transcribed words with timing information."""

    words: list[Word] = field(default_factory=list)

# Module-level model cache: {model_name: model_object}
_MODEL_CACHE: dict[str, Any] = {}

_DEFAULT_MODEL = "base"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _load_model(model_name: str = _DEFAULT_MODEL) -> Any:
    """Load (or return cached) Whisper model.  Import is lazy so that callers
    can import this module without whisper installed."""
    if model_name not in _MODEL_CACHE:
        import whisper  # noqa: PLC0415 — intentional lazy import
        _MODEL_CACHE[model_name] = whisper.load_model(model_name)
    return _MODEL_CACHE[model_name]


def _cache_path(audio: Path) -> Path:
    """Return the sidecar cache file path for *audio*."""
    return audio.parent / (audio.name + ".transcription.json")


def _read_cache(audio: Path, audio_hash: str) -> list[dict] | None:
    """Return cached segments if the cache exists and the hash matches, else None."""
    cache = _cache_path(audio)
    if not cache.exists():
        return None
    try:
        data = json.loads(cache.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if data.get("audio_hash") != audio_hash:
        return None
    return data.get("segments")


def _write_cache(audio: Path, audio_hash: str, segments: list[dict]) -> None:
    """Write segments to the sidecar cache file."""
    cache = _cache_path(audio)
    payload = {"audio_hash": audio_hash, "segments": segments}
    cache.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def transcribe(
    audio: Path,
    *,
    model_name: str = _DEFAULT_MODEL,
    force: bool = False,
) -> list[dict]:
    """Transcribe *audio* with Whisper and return a list of segment dicts.

    Each segment dict contains at least ``start`` (float), ``end`` (float),
    and ``text`` (str) keys — the raw output from Whisper.

    Parameters
    ----------
    audio:
        Path to the audio file to transcribe.
    model_name:
        Whisper model size.  Defaults to ``"base"``.
    force:
        If ``True``, bypass the cache and always run Whisper.

    Returns
    -------
    list[dict]
        Whisper segment dicts.
    """
    audio = Path(audio)
    audio_hash = file_sha256(audio)

    if not force:
        cached = _read_cache(audio, audio_hash)
        if cached is not None:
            return cached

    model = _load_model(model_name)
    result = model.transcribe(str(audio))
    segments: list[dict] = result["segments"]

    _write_cache(audio, audio_hash, segments)
    return segments
