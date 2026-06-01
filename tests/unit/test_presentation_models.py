from pathlib import Path

import pytest

from obify.presentation.models import (
    EpisodeTreatment,
    PresentationError,
    PresentationIntent,
    PresentationPlan,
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
