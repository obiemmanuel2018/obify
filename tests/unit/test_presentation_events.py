from pathlib import Path

import pytest

from obify.core.models import (
    AudioSettings,
    OutputSettings,
    Scene,
    SceneList,
    StillVisual,
    VisualClip,
)
from obify.core.transcription import Transcription, Word
from obify.presentation import (
    PresentationError,
    PresentationEventIntent,
    PresentationEventTrigger,
    resolve_presentation_events,
)


def _scene_list() -> SceneList:
    return SceneList(
        title="Episode",
        slug="episode",
        output=OutputSettings(
            width=1920,
            height=1080,
            framerate=30,
            codec="h264",
        ),
        scenes=[
            Scene(
                id="scene-01",
                start_sec=0.0,
                duration_sec=10.0,
                voiceover_path=None,
                visuals=[
                    VisualClip(
                        StillVisual(Path("a.png")),
                        duration_sec=4.0,
                        id="clip-01",
                    ),
                    VisualClip(
                        StillVisual(Path("b.png")),
                        duration_sec=6.0,
                        id="clip-02",
                    ),
                ],
                transition_in=None,
            )
        ],
        audio=AudioSettings(),
        intro=None,
        outro=None,
    )


def _transcription() -> Transcription:
    return Transcription(
        words=[
            Word(start=0.0, end=0.5, text="Judas"),
            Word(start=0.5, end=1.0, text="heard"),
            Word(start=1.0, end=1.5, text="the"),
            Word(start=1.5, end=2.0, text="truth"),
            Word(start=2.0, end=2.5, text="but"),
            Word(start=2.5, end=3.0, text="loved"),
            Word(start=3.0, end=3.5, text="money."),
            Word(start=5.0, end=5.5, text="Then"),
            Word(start=5.5, end=6.0, text="everything"),
            Word(start=6.0, end=6.5, text="changed."),
        ]
    )


def test_resolve_presentation_events_anchors_phrase_to_voiceover_words() -> None:
    events = resolve_presentation_events(
        (
            PresentationEventIntent(
                id="event-01",
                scene_id="scene-01",
                component="kinetic_quote",
                trigger=PresentationEventTrigger(kind="phrase", phrase="loved money"),
                variant="revelation",
                placement="center_low",
                weight="strong",
                duration_sec=2.0,
                props={"quote": "but loved money"},
            ),
        ),
        _scene_list(),
        {"scene-01": _transcription()},
    )

    assert len(events) == 1
    event = events[0]
    assert event.from_frame == 75
    assert event.duration_in_frames == 60
    assert event.variant == "revelation"
    assert event.placement == "center_low"
    assert event.weight == "strong"
    assert event.props == {"quote": "but loved money"}
    assert event.metadata["resolution"] == "voiceover_phrase"
    assert event.metadata["trigger_end_sec"] == pytest.approx(3.5)


def test_resolve_presentation_events_extends_duration_for_readability() -> None:
    events = resolve_presentation_events(
        (
            PresentationEventIntent(
                id="event-01",
                scene_id="scene-01",
                component="evidence_split",
                trigger=PresentationEventTrigger(kind="phrase", phrase="heard the truth"),
                props={
                    "title": "Why This Story Still Hurts",
                    "items": [
                        "Judas heard the truth",
                        "He saw miracles",
                        "He walked with Jesus",
                    ],
                },
            ),
        ),
        _scene_list(),
        {"scene-01": _transcription()},
    )

    event = events[0]
    assert event.from_frame == 15
    assert event.duration_in_frames >= 180
    assert event.display["policy"] == "readable-v1"
    assert event.display["item_count"] == 3
    assert event.display["word_count"] >= 14
    assert event.metadata["trigger_end_sec"] == pytest.approx(2.0)


def test_resolve_presentation_events_anchors_child_items_when_available() -> None:
    events = resolve_presentation_events(
        (
            PresentationEventIntent(
                id="event-01",
                scene_id="scene-01",
                component="evidence_split",
                trigger=PresentationEventTrigger(kind="phrase", phrase="heard the truth"),
                props={
                    "title": "Why This Story Still Hurts",
                    "items": [
                        {"text": "Judas heard the truth", "anchor": "heard the truth"},
                        {"text": "Then everything changed", "anchor": "everything changed"},
                    ],
                },
            ),
        ),
        _scene_list(),
        {"scene-01": _transcription()},
    )

    event = events[0]
    assert event.child_timings[0]["key"] == "items.0"
    assert event.child_timings[0]["from_frame"] == 0
    assert event.child_timings[0]["resolution"] == "voiceover_phrase"
    assert event.child_timings[1]["from_frame"] == 150
    assert event.child_timings[1]["resolution"] == "voiceover_phrase"


def test_resolve_presentation_events_matches_phrase_at_quote_boundary() -> None:
    events = resolve_presentation_events(
        (
            PresentationEventIntent(
                id="event-01",
                scene_id="scene-01",
                component="kinetic_quote",
                trigger=PresentationEventTrigger(
                    kind="phrase",
                    phrase="One of you will betray Me",
                ),
                duration_sec=2.0,
            ),
        ),
        _scene_list(),
        {
            "scene-01": Transcription(
                words=[
                    Word(start=0.0, end=0.5, text="'One"),
                    Word(start=0.5, end=1.0, text="of"),
                    Word(start=1.0, end=1.5, text="you"),
                    Word(start=1.5, end=2.0, text="will"),
                    Word(start=2.0, end=2.5, text="betray"),
                    Word(start=2.5, end=3.0, text="Me.'"),
                ]
            )
        },
    )

    assert events[0].from_frame == 0
    assert events[0].metadata["resolution"] == "voiceover_phrase"
    assert events[0].metadata["trigger_end_sec"] == pytest.approx(3.0)


def test_resolve_presentation_events_falls_back_when_phrase_is_missing() -> None:
    events = resolve_presentation_events(
        (
            PresentationEventIntent(
                id="event-01",
                scene_id="scene-01",
                component="data_moment",
                trigger=PresentationEventTrigger(kind="phrase", phrase="missing phrase"),
                duration_sec=2.0,
            ),
        ),
        _scene_list(),
        {"scene-01": _transcription()},
    )

    assert events[0].from_frame == 150
    assert events[0].duration_in_frames == 60
    assert events[0].metadata["resolution"] == "fallback_phrase_not_found"


def test_resolve_presentation_events_clamps_manual_event_to_scene_end() -> None:
    events = resolve_presentation_events(
        (
            PresentationEventIntent(
                id="event-01",
                scene_id="scene-01",
                component="timeline_beat",
                trigger=PresentationEventTrigger(kind="manual", start_sec=9.5),
                duration_sec=3.0,
            ),
        ),
        _scene_list(),
        {},
    )

    assert events[0].from_frame == 210
    assert events[0].duration_in_frames == 90
    assert events[0].metadata["resolution"] == "manual"


def test_resolve_presentation_events_uses_clip_start_trigger() -> None:
    events = resolve_presentation_events(
        (
            PresentationEventIntent(
                id="event-01",
                scene_id="scene-01",
                component="evidence_split",
                trigger=PresentationEventTrigger(kind="clip_start", clip_id="clip-02"),
                duration_sec=1.0,
            ),
        ),
        _scene_list(),
        {},
    )

    assert events[0].from_frame == 120
    assert events[0].duration_in_frames == 30
    assert events[0].metadata["resolution"] == "clip_start"


def test_resolve_presentation_events_rejects_unknown_scene() -> None:
    with pytest.raises(PresentationError, match="references unknown scene"):
        resolve_presentation_events(
            (
                PresentationEventIntent(
                    id="event-01",
                    scene_id="missing",
                    component="data_moment",
                    trigger=PresentationEventTrigger(kind="scene_start"),
                ),
            ),
            _scene_list(),
            {},
        )
