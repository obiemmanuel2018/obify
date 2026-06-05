import pytest

from obify.presentation.grammar import (
    ChannelPresentationGrammar,
    PresentationGrammarError,
    presentation_grammar_from_dict,
)


def test_presentation_grammar_parses_channel_style_policy() -> None:
    grammar = presentation_grammar_from_dict(
        {
            "format_profile": "reported_update",
            "density": "low_to_medium",
            "max_active_overlays": 1,
            "source_policy": "compact",
            "chart_policy": "prefer_renderer_charts",
            "motion_style": "restrained",
            "darkness_limit": "medium",
            "avoid": [
                "theatrical_red_boxes",
                "paragraph_overlays",
            ],
        }
    )

    assert grammar == ChannelPresentationGrammar(
        format_profile="reported_update",
        density="low_to_medium",
        max_active_overlays=1,
        source_policy="compact",
        chart_policy="prefer_renderer_charts",
        motion_style="restrained",
        darkness_limit="medium",
        avoid=("theatrical_red_boxes", "paragraph_overlays"),
    )
    assert grammar.to_dict()["avoid"] == [
        "theatrical_red_boxes",
        "paragraph_overlays",
    ]


def test_presentation_grammar_defaults_to_restrained_policy() -> None:
    grammar = presentation_grammar_from_dict({})

    assert grammar == ChannelPresentationGrammar()
    assert grammar.to_dict() == {
        "density": "medium",
        "max_active_overlays": 1,
        "source_policy": "compact",
        "chart_policy": "prefer_renderer_charts",
        "motion_style": "restrained",
        "darkness_limit": "medium",
    }


def test_presentation_grammar_rejects_unknown_keys() -> None:
    with pytest.raises(PresentationGrammarError, match="unsupported key"):
        presentation_grammar_from_dict({"card_radius": "large"})


def test_presentation_grammar_rejects_unknown_density() -> None:
    with pytest.raises(PresentationGrammarError, match="unsupported channel presentation density"):
        presentation_grammar_from_dict({"density": "chaotic"})


def test_presentation_grammar_rejects_duplicate_avoid_terms() -> None:
    with pytest.raises(PresentationGrammarError, match="contains duplicate"):
        presentation_grammar_from_dict({"avoid": ["dark_cards", "dark_cards"]})
