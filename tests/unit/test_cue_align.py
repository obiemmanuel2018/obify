"""Unit tests for obify.core.cue_align.

Tests cover:
- Exact single-word match
- Exact multi-word match (returns first word's start time)
- Case and punctuation insensitivity
- Fuzzy match for Whisper mishears (e.g. "shifra" for "Shiphrah")
- Unfound cue raises CueNotFoundError with a clear message
- Empty cue raises CueNotFoundError
"""
from __future__ import annotations

import pytest

from obify.core.transcription import Transcription, Word
from obify.core.cue_align import CueNotFoundError, find_cue


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_transcription(*words: tuple[float, float, str]) -> Transcription:
    """Build a Transcription from (start, end, text) tuples."""
    return Transcription(words=[Word(start=s, end=e, text=t) for s, e, t in words])


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestFindCue:

    def test_exact_single_word_returns_start_time(self):
        """An exact word match returns that word's start time."""
        t = _make_transcription(
            (0.0, 0.5, "In"),
            (0.5, 1.2, "the"),
            (1.2, 2.0, "beginning"),
        )
        assert find_cue(t, "beginning") == pytest.approx(1.2)

    def test_exact_multiword_returns_first_words_start(self):
        """A multi-word cue returns the FIRST word's start time."""
        t = _make_transcription(
            (0.0, 0.4, "In"),
            (0.4, 0.8, "the"),
            (0.8, 1.5, "beginning"),
            (1.5, 2.0, "God"),
            (2.0, 2.8, "created"),
        )
        assert find_cue(t, "beginning God") == pytest.approx(0.8)

    def test_case_and_punctuation_insensitive(self):
        """Matching ignores case and strips punctuation."""
        t = _make_transcription(
            (0.0, 0.5, "they"),
            (0.5, 0.9, "SAID"),
            (0.9, 1.6, "Egypt!"),
        )
        assert find_cue(t, "they said Egypt") == pytest.approx(0.0)

    def test_fuzzy_match_handles_whisper_mishears(self):
        """Fuzzy matching finds 'Shiphrah' even when Whisper transcribed 'shifra'."""
        t = _make_transcription(
            (0.0, 0.4, "midwives"),
            (0.4, 0.7, "named"),
            (0.7, 1.2, "shifra"),
            (1.2, 1.8, "and"),
            (1.8, 2.3, "puah"),
        )
        result = find_cue(t, "Shiphrah")
        assert result == pytest.approx(0.7)

    def test_unfound_cue_raises_with_message(self):
        """A cue not in the transcription raises CueNotFoundError."""
        t = _make_transcription(
            (0.0, 1.0, "hello"),
            (1.0, 2.0, "world"),
        )
        with pytest.raises(CueNotFoundError, match="goodbye"):
            find_cue(t, "goodbye")

    def test_empty_cue_raises(self):
        """An empty cue string raises CueNotFoundError."""
        t = _make_transcription(
            (0.0, 1.0, "hello"),
        )
        with pytest.raises(CueNotFoundError):
            find_cue(t, "")


class TestAfterSec:
    """Cue search respects an after_sec floor for monotonic alignment."""

    def test_after_sec_skips_earlier_occurrences(self):
        """A cue that appears twice resolves to the second when after_sec excludes the first."""
        t = _make_transcription(
            (0.0, 0.4, "Hebrew"),
            (0.4, 0.8, "women"),
            (1.0, 2.0, "and"),
            (2.0, 2.4, "elsewhere"),
            (5.0, 5.4, "Hebrew"),
            (5.4, 5.8, "women"),
        )
        # Without floor: matches first occurrence
        assert find_cue(t, "Hebrew women") == pytest.approx(0.0)
        # With floor past the first: matches second
        assert find_cue(t, "Hebrew women", after_sec=2.0) == pytest.approx(5.0)

    def test_after_sec_allows_match_at_exact_boundary(self):
        """A cue at exactly after_sec is still a valid match."""
        t = _make_transcription(
            (0.0, 0.4, "first"),
            (3.0, 3.4, "second"),
        )
        assert find_cue(t, "second", after_sec=3.0) == pytest.approx(3.0)

    def test_after_sec_with_no_eligible_words_raises(self):
        """When after_sec excludes all words, raises CueNotFoundError with the floor noted."""
        t = _make_transcription(
            (0.0, 0.4, "only"),
            (0.4, 0.8, "early"),
        )
        with pytest.raises(CueNotFoundError, match="at/after"):
            find_cue(t, "only", after_sec=10.0)

    def test_after_sec_default_is_zero(self):
        """Calling without after_sec is identical to after_sec=0.0 — backward compat."""
        t = _make_transcription(
            (0.0, 0.4, "hello"),
            (1.0, 1.4, "world"),
        )
        assert find_cue(t, "hello") == find_cue(t, "hello", after_sec=0.0)
