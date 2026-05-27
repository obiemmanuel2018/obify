import pytest

from obify.core.transcription import Transcription, Word
from obify.core.sentence_timing import (
    _sentence_end_timestamps,
    find_anchor_start_timestamp,
    infer_visual_durations,
    infer_visual_durations_from_anchors,
    validate_visual_anchors,
)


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


def test_one_clip_per_sentence():
    """3 sentences ending at 2, 5, 9; scene_duration=10; 3 clips → [2, 3, 5] (last extended to VO end)."""
    t = _t([
        (0.0, 1.0, "First"), (1.0, 2.0, "sentence."),
        (2.0, 4.0, "Second"), (4.0, 5.0, "sentence."),
        (5.0, 8.0, "Third"), (8.0, 9.0, "sentence."),
    ])
    durations = infer_visual_durations(3, t, scene_duration=10.0)
    assert durations == pytest.approx([2.0, 3.0, 5.0])


def test_one_clip_per_sentence_sum_equals_scene_duration():
    """When last sentence ends before VO, the final clip extends to scene end."""
    t = _t([
        (0.0, 1.0, "First"), (1.0, 2.0, "sentence."),
        (2.0, 4.0, "Second"), (4.0, 5.0, "sentence."),
        (5.0, 8.0, "Third"), (8.0, 9.0, "sentence."),
    ])
    durations = infer_visual_durations(3, t, scene_duration=10.0)
    assert sum(durations) == pytest.approx(10.0)


def test_fewer_clips_than_sentences_groups_consecutive():
    t = _t([
        (0.0, 1.0, "a"), (1.0, 2.0, "one."),
        (2.0, 3.0, "b"), (3.0, 4.0, "two."),
        (4.0, 5.0, "c"), (5.0, 6.0, "three."),
        (6.0, 7.0, "d"), (7.0, 8.0, "four."),
        (8.0, 9.0, "e"), (9.0, 10.0, "five."),
        (10.0, 11.0, "f"), (11.0, 12.0, "six."),
    ])
    durations = infer_visual_durations(3, t, scene_duration=12.0)
    assert durations == pytest.approx([4.0, 4.0, 4.0])


def test_more_clips_than_sentences_splits_evenly():
    t = _t([
        (0.0, 4.0, "First"), (4.0, 5.0, "sentence."),
        (5.0, 9.0, "Second"), (9.0, 10.0, "sentence."),
    ])
    durations = infer_visual_durations(4, t, scene_duration=10.0)
    assert durations == pytest.approx([2.5, 2.5, 2.5, 2.5])


def test_zero_sentences_falls_back_to_equal_split():
    t = _t([(0.0, 5.0, "no"), (5.0, 10.0, "punctuation")])
    durations = infer_visual_durations(2, t, scene_duration=10.0)
    assert durations == pytest.approx([5.0, 5.0])


def test_durations_sum_to_scene_duration():
    t = _t([
        (0.0, 1.0, "a"), (1.0, 2.0, "one."),
        (2.0, 3.0, "b"), (3.0, 4.0, "two."),
        (4.0, 5.0, "c"), (5.0, 6.0, "three."),
    ])
    durations = infer_visual_durations(5, t, scene_duration=6.0)
    assert sum(durations) == pytest.approx(6.0)


def test_zero_clips_returns_empty():
    t = _t([(0.0, 1.0, "anything.")])
    assert infer_visual_durations(0, t, scene_duration=5.0) == []


class _Clip:
    def __init__(self, *, anchor=None):
        self.anchor = anchor


def test_find_anchor_start_timestamp_matches_phrase_tokens():
    t = _t([
        (0.0, 0.3, "He"),
        (0.3, 0.7, "waited"),
        (0.7, 1.0, "for"),
        (1.0, 1.4, "years."),
    ])
    assert find_anchor_start_timestamp(t, "waited for years") == pytest.approx(0.3)


def test_infer_visual_durations_from_anchors_uses_phrases():
    t = _t([
        (0.0, 0.5, "He"),
        (0.5, 1.0, "waited"),
        (1.0, 1.5, "for"),
        (1.5, 2.0, "years."),
        (2.0, 2.5, "Then,"),
        (2.5, 3.0, "everything"),
        (3.0, 4.0, "changed."),
    ])
    clips = [
        _Clip(anchor="He waited for years"),
        _Clip(anchor="everything changed"),
    ]
    durations = infer_visual_durations_from_anchors(clips, t, scene_duration=5.0)
    assert durations == pytest.approx([2.5, 2.5])


def test_infer_visual_durations_from_anchors_returns_none_when_unresolvable():
    t = _t([
        (0.0, 0.5, "He"),
        (0.5, 1.0, "waited."),
    ])
    clips = [
        _Clip(anchor="missing phrase"),
        _Clip(anchor="He waited"),
    ]
    assert infer_visual_durations_from_anchors(clips, t, scene_duration=2.0) is None


def test_validate_visual_anchors_reports_clip_timestamps_and_durations():
    t = _t([
        (0.0, 0.5, "He"),
        (0.5, 1.0, "waited."),
        (2.0, 2.5, "everything"),
        (2.5, 5.0, "changed."),
    ])
    clips = [
        _Clip(anchor="He waited"),
        _Clip(anchor="everything changed"),
    ]

    report = validate_visual_anchors(clips, t, scene_duration=5.0, scene_id="s1")

    assert report.ok is True
    assert [clip.clip_id for clip in report.clips] == ["s1_clip_01", "s1_clip_02"]
    assert [clip.start_sec for clip in report.clips] == pytest.approx([0.0, 2.0])
    assert [clip.duration_sec for clip in report.clips] == pytest.approx([2.0, 3.0])
    assert report.issues == ()


def test_validate_visual_anchors_reports_missing_and_unmatched_anchors():
    t = _t([(0.0, 0.5, "He"), (0.5, 1.0, "waited.")])
    clips = [
        _Clip(anchor=None),
        _Clip(anchor="missing phrase"),
    ]

    report = validate_visual_anchors(clips, t, scene_duration=2.0, scene_id="s1")

    assert report.ok is False
    assert [issue.message for issue in report.issues] == [
        "missing anchor for inferred visual clip",
        "anchor phrase was not found in voiceover alignment",
    ]
