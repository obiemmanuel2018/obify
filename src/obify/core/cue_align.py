"""Fuzzy cue-to-timestamp alignment for Whisper transcriptions.

Given a ``Transcription`` and a plain-text cue phrase, ``find_cue`` returns
the start time (in seconds) of the first word of the matching span.

Matching strategy
-----------------
1. Normalise every word — lowercase, strip punctuation, strip diacritics.
2. Try an **exact** sliding window over the normalised word sequence.
3. If no exact match is found, fall back to **fuzzy** matching using
   ``difflib.SequenceMatcher``.  Each cue word is compared to the
   corresponding transcript word; the *average* ratio across the cue words
   must meet ``fuzzy_threshold``.

Only stdlib imports (``difflib``, ``unicodedata``, ``string``) are used.
"""
from __future__ import annotations

import difflib
import string
import unicodedata

from obify.core.transcription import Transcription


# ---------------------------------------------------------------------------
# Public exception
# ---------------------------------------------------------------------------

class CueNotFoundError(LookupError):
    """Raised when a cue phrase cannot be found in the transcription."""


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _normalise(text: str) -> str:
    """Lowercase, strip diacritics, and remove punctuation."""
    # Case-fold
    text = text.lower()
    # Strip diacritics (NFD decompose then drop combining marks)
    text = "".join(
        ch for ch in unicodedata.normalize("NFD", text)
        if unicodedata.category(ch) != "Mn"
    )
    # Strip punctuation
    text = text.translate(str.maketrans("", "", string.punctuation))
    return text.strip()


def _fuzzy_ratio(a: str, b: str) -> float:
    """Return SequenceMatcher ratio between two already-normalised strings."""
    return difflib.SequenceMatcher(None, a, b).ratio()


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def find_cue(
    transcription: Transcription,
    cue: str,
    *,
    fuzzy_threshold: float = 0.6,
    after_sec: float = 0.0,
) -> float:
    """Return the start time (seconds) of *cue* within *transcription*.

    Parameters
    ----------
    transcription:
        A ``Transcription`` object containing word-level timing.
    cue:
        A plain-text phrase to search for (single or multiple words).
    fuzzy_threshold:
        Minimum average SequenceMatcher ratio (per word) accepted as a fuzzy
        match.  Lowering this value accepts more distant matches.
    after_sec:
        Only search at or after this timestamp. Critical for sequences of
        cues — without it, a generic cue like "Hebrew women" matches the
        first occurrence even if that's earlier than the previous cue,
        breaking monotonicity and producing wildly wrong durations.

    Returns
    -------
    float
        Start time of the **first** word of the matching span at or after
        ``after_sec``.

    Raises
    ------
    CueNotFoundError
        If the cue is empty or cannot be found (exactly or fuzzily) in the
        transcription at or after ``after_sec``.
    """
    cue = cue.strip()
    if not cue:
        raise CueNotFoundError("Cue must not be empty.")

    cue_words = cue.split()
    cue_norm = [_normalise(w) for w in cue_words]
    n = len(cue_norm)

    words = transcription.words
    # Restrict search to words at/after the floor. Use the global word list's
    # indices internally so timestamps come from the original Word objects.
    first_eligible = next(
        (i for i, w in enumerate(words) if w.start >= after_sec),
        len(words),
    )
    transcript_norm = [_normalise(w.text) for w in words]

    # --- Pass 1: exact match (at or after first_eligible) ---
    for i in range(first_eligible, len(words) - n + 1):
        if transcript_norm[i : i + n] == cue_norm:
            return words[i].start

    # --- Pass 2: fuzzy match (at or after first_eligible) ---
    best_ratio = 0.0
    best_index = -1
    for i in range(first_eligible, len(words) - n + 1):
        ratios = [
            _fuzzy_ratio(transcript_norm[i + j], cue_norm[j])
            for j in range(n)
        ]
        avg = sum(ratios) / n
        if avg > best_ratio:
            best_ratio = avg
            best_index = i

    if best_index >= 0 and best_ratio >= fuzzy_threshold:
        return words[best_index].start

    raise CueNotFoundError(
        f"Cue {cue!r} not found in transcription at/after {after_sec:.2f}s "
        f"(best fuzzy ratio: {best_ratio:.2f}, threshold: {fuzzy_threshold})."
    )
