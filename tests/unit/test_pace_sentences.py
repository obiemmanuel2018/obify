from pathlib import Path
from unittest.mock import MagicMock

import pytest

from obify.core.models import Scene, StillVisual, VisualClip
from obify.core.transcription import Transcription, Word
from obify.core.pace.sentences import compute_durations, _sentence_end_timestamps


def _t(words: list[tuple[float, float, str]]) -> Transcription:
    return Transcription(words=[Word(start=s, end=e, text=t) for s, e, t in words])


def test_sentence_end_timestamps_finds_period_questions_exclaims():
    t = _t([
        (0.0, 0.4, "Egypt."),
        (0.4, 0.8, "The"),
        (0.8, 1.2, "century."),
        (1.2, 1.6, "Really"),
        (1.6, 2.0, "though?"),
        (2.0, 2.4, "Yes"),
        (2.4, 2.8, "really!"),
    ])
    assert _sentence_end_timestamps(t) == [0.4, 1.2, 2.0, 2.8]


def test_sentence_end_timestamps_ignores_words_without_terminator():
    t = _t([(0.0, 0.4, "no"), (0.4, 0.8, "punctuation")])
    assert _sentence_end_timestamps(t) == []


def _scene(num_clips: int) -> Scene:
    return Scene(
        id="s",
        start_sec=0.0,
        duration_sec=10.0,
        voiceover_path=Path("/vo.mp3"),
        visuals=[
            VisualClip(visual=StillVisual(path=Path(f"/{i}.png")))
            for i in range(num_clips)
        ],
        transition_in=None,
        pace="sentences",
    )


def test_one_clip_per_sentence():
    """3 sentences ending at 2, 5, 9; scene_duration=10; 3 clips → [2, 3, 5] (last extended to VO end)."""
    t = _t([
        (0.0, 1.0, "First"), (1.0, 2.0, "sentence."),
        (2.0, 4.0, "Second"), (4.0, 5.0, "sentence."),
        (5.0, 8.0, "Third"), (8.0, 9.0, "sentence."),
    ])
    result = compute_durations(_scene(3), t, scene_duration=10.0, settings=None)
    assert result.durations == pytest.approx([2.0, 3.0, 5.0])
    assert result.ken_burns is None


def test_one_clip_per_sentence_sum_equals_scene_duration():
    """When last sentence ends before VO, the final clip extends to scene end."""
    t = _t([
        (0.0, 1.0, "First"), (1.0, 2.0, "sentence."),
        (2.0, 4.0, "Second"), (4.0, 5.0, "sentence."),
        (5.0, 8.0, "Third"), (8.0, 9.0, "sentence."),
    ])
    result = compute_durations(_scene(3), t, scene_duration=10.0, settings=None)
    assert sum(result.durations) == pytest.approx(10.0)


def test_fewer_clips_than_sentences_groups_consecutive():
    t = _t([
        (0.0, 1.0, "a"), (1.0, 2.0, "one."),
        (2.0, 3.0, "b"), (3.0, 4.0, "two."),
        (4.0, 5.0, "c"), (5.0, 6.0, "three."),
        (6.0, 7.0, "d"), (7.0, 8.0, "four."),
        (8.0, 9.0, "e"), (9.0, 10.0, "five."),
        (10.0, 11.0, "f"), (11.0, 12.0, "six."),
    ])
    result = compute_durations(_scene(3), t, scene_duration=12.0, settings=None)
    assert result.durations == pytest.approx([4.0, 4.0, 4.0])


def test_more_clips_than_sentences_splits_evenly():
    t = _t([
        (0.0, 4.0, "First"), (4.0, 5.0, "sentence."),
        (5.0, 9.0, "Second"), (9.0, 10.0, "sentence."),
    ])
    result = compute_durations(_scene(4), t, scene_duration=10.0, settings=None)
    assert result.durations == pytest.approx([2.5, 2.5, 2.5, 2.5])


def test_zero_sentences_falls_back_to_equal_split():
    t = _t([(0.0, 5.0, "no"), (5.0, 10.0, "punctuation")])
    result = compute_durations(_scene(2), t, scene_duration=10.0, settings=None)
    assert result.durations == pytest.approx([5.0, 5.0])


def test_durations_sum_to_scene_duration():
    t = _t([
        (0.0, 1.0, "a"), (1.0, 2.0, "one."),
        (2.0, 3.0, "b"), (3.0, 4.0, "two."),
        (4.0, 5.0, "c"), (5.0, 6.0, "three."),
    ])
    result = compute_durations(_scene(5), t, scene_duration=6.0, settings=None)
    assert sum(result.durations) == pytest.approx(6.0)
