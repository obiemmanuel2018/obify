import pytest

from obify.presentation import (
    EpisodeTreatment,
    PresentationError,
    PresentationIntent,
    ScenePresentationIntent,
    load_builtin_catalog,
    validate_intent_against_catalog,
)


def _intent(*, pattern: str, props: dict) -> PresentationIntent:
    return PresentationIntent(
        version=1,
        treatment=EpisodeTreatment(
            template_family="documentary",
            style_pack="documentary_editorial",
        ),
        scenes=(
            ScenePresentationIntent(
                scene_id="scene-01",
                pattern=pattern,
                props=props,
            ),
        ),
    )


def test_catalog_validation_accepts_registered_pattern_props() -> None:
    validate_intent_against_catalog(
        _intent(
            pattern="kinetic_quote",
            props={"quote": "A sourced line.", "attribution": "Archive interview"},
        ),
        load_builtin_catalog(),
    )


def test_catalog_validation_rejects_missing_required_pattern_prop() -> None:
    with pytest.raises(PresentationError, match="missing required props: quote"):
        validate_intent_against_catalog(
            _intent(pattern="kinetic_quote", props={}),
            load_builtin_catalog(),
        )


def test_catalog_validation_rejects_additional_pattern_prop() -> None:
    with pytest.raises(PresentationError, match="unsupported props: css"):
        validate_intent_against_catalog(
            _intent(pattern="kinetic_quote", props={"quote": "A sourced line.", "css": "x"}),
            load_builtin_catalog(),
        )
