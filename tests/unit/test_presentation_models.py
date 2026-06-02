from pathlib import Path

import pytest

from obify.presentation.models import (
    EpisodeTreatment,
    PresentationError,
    PresentationIntent,
    PresentationPlan,
    ScenePresentationEventIntent,
    ResolvedScenePresentation,
    ScenePresentationIntent,
)


def test_presentation_intent_serializes_semantic_direction() -> None:
    intent = PresentationIntent(
        version=1,
        treatment=EpisodeTreatment(
            template_family="documentary",
            style_pack="footnoted",
            mood="investigative",
        ),
        scenes=(
            ScenePresentationIntent(
                scene_id="scene-01",
                pattern="archive_focus",
                purpose="establish the evidence",
                props={"reference": Path("assets/archive.jpg")},
            ),
        ),
    )

    assert intent.to_dict() == {
        "version": 1,
        "treatment": {
            "template_family": "documentary",
            "style_pack": "footnoted",
            "mood": "investigative",
            "metadata": {},
        },
        "scenes": [
            {
                "scene_id": "scene-01",
                "pattern": "archive_focus",
                "intensity": "medium",
                "purpose": "establish the evidence",
                "props": {"reference": "assets/archive.jpg"},
            }
        ],
        "metadata": {},
    }


def test_presentation_plan_rejects_duplicate_scene_assignments() -> None:
    scene = ResolvedScenePresentation(
        scene_id="scene-01",
        pattern="archive_focus",
        variant="slow_push",
    )

    with pytest.raises(
        PresentationError,
        match="duplicate presentation plan scene assignment",
    ):
        PresentationPlan(
            version=1,
            template_family="documentary",
            style_pack="footnoted",
            seed="episode-01",
            scenes=(scene, scene),
        )


def test_scene_intent_rejects_unknown_intensity() -> None:
    with pytest.raises(PresentationError, match="unsupported presentation intensity"):
        ScenePresentationIntent(
            scene_id="scene-01",
            intensity="extreme",  # type: ignore[arg-type]
        )


def test_presentation_intent_flattens_nested_scene_events() -> None:
    intent = PresentationIntent(
        version=1,
        treatment=EpisodeTreatment(
            template_family="documentary",
            style_pack="documentary_editorial",
        ),
        scenes=(
            ScenePresentationIntent(
                scene_id="scene-01",
                pattern="full_frame_visual",
                events=(
                    ScenePresentationEventIntent(
                        id="scene-01-event-01",
                        anchor="Judas was there",
                        component="kinetic_quote",
                        variant="whisper",
                        placement="lower_left",
                        weight="strong",
                        duration_sec=3.0,
                        props={"quote": "Judas was there"},
                    ),
                ),
            ),
        ),
    )

    event = intent.event_intents()[0]

    assert event.scene_id == "scene-01"
    assert event.component == "kinetic_quote"
    assert event.trigger.kind == "phrase"
    assert event.trigger.phrase == "Judas was there"
    assert event.variant == "whisper"
    assert event.placement == "lower_left"
    assert event.weight == "strong"
    assert event.metadata["source"] == "scene.events"
    assert intent.to_dict()["scenes"][0]["events"] == [
        {
            "id": "scene-01-event-01",
            "component": "kinetic_quote",
            "anchor": "Judas was there",
            "variant": "whisper",
            "placement": "lower_left",
            "weight": "strong",
            "duration_sec": 3.0,
            "props": {"quote": "Judas was there"},
            "metadata": {},
        }
    ]


def test_scene_event_rejects_long_anchor() -> None:
    with pytest.raises(PresentationError, match="short voiceover phrase"):
        ScenePresentationEventIntent(
            id="scene-01-event-01",
            anchor="this anchor is much too long to be a reliable voiceover phrase",
            component="kinetic_quote",
            props={"quote": "too long"},
        )


def test_scene_event_rejects_sentence_punctuation_anchor() -> None:
    with pytest.raises(PresentationError, match="sentence punctuation"):
        ScenePresentationEventIntent(
            id="scene-01-event-01",
            anchor="Judas was there.",
            component="kinetic_quote",
            props={"quote": "Judas was there"},
        )


def test_scene_event_rejects_unknown_semantic_overlay_fields() -> None:
    with pytest.raises(PresentationError, match="unsupported scene presentation event placement"):
        ScenePresentationEventIntent(
            id="scene-01-event-01",
            anchor="Judas was there",
            component="kinetic_quote",
            placement="middle_card",  # type: ignore[arg-type]
            props={"quote": "Judas was there"},
        )
