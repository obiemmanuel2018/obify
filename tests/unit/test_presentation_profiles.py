from pathlib import Path

import pytest

from obify.presentation.profiles import (
    FormatProfileError,
    format_profile_catalog_from_dict,
    load_builtin_format_profiles,
    load_format_profiles,
)
from obify.presentation.tone import resolve_news_presentation_tone


def test_builtin_news_profiles_expose_reported_update_rules() -> None:
    catalog = load_builtin_format_profiles("news")

    profile = catalog.profile("reported_update")

    assert profile is not None
    assert profile.content_mode == "news"
    assert profile.max_active_overlays == 1
    assert profile.max_scene_density == "medium"
    assert profile.preferred_jobs_per_scene == 2
    assert profile.allows_job("headline")
    assert profile.allows_job("source_citation")
    assert profile.allows_job("verified_claim")
    assert profile.preferred_patterns["headline"] == "headline_card"
    assert profile.preferred_patterns["chart"] == "simple_chart"
    assert profile.text_limits.headline == 72
    assert profile.text_limits.source_context == 90
    assert profile.layout_rules.one_active_overlay is True
    assert profile.layout_rules.no_bottom_overlay_over_headline is True


def test_builtin_news_profiles_include_scalable_format_set() -> None:
    catalog = load_builtin_format_profiles("news")

    ids = {profile.id for profile in catalog.profiles}

    assert {
        "reported_update",
        "breaking_update",
        "macro_explainer",
        "market_brief",
        "earnings_breakdown",
        "policy_analysis",
        "geopolitical_brief",
        "tech_review",
    }.issubset(ids)
    assert [profile.id for profile in catalog.profiles_for_content_mode("review")] == [
        "tech_review"
    ]


def test_builtin_news_profiles_resolve_renderer_tones() -> None:
    catalog = load_builtin_format_profiles("news")

    assert resolve_news_presentation_tone(catalog.profile("reported_update")) == "general"
    assert resolve_news_presentation_tone(catalog.profile("market_brief")) == "finance"
    assert resolve_news_presentation_tone(catalog.profile("macro_explainer")) == "macro"
    assert resolve_news_presentation_tone(catalog.profile("tech_review")) == "review"


def test_load_format_profiles_supports_external_yaml(tmp_path: Path) -> None:
    path = tmp_path / "profiles.yaml"
    path.write_text(
        """
profiles:
  - id: educational_explainer
    content_mode: education
    max_active_overlays: 1
    max_scene_density: low
    preferred_jobs_per_scene: 2
    allowed_jobs: [headline, definition, chart, watch_next]
    preferred_patterns:
      headline: chapter_card
      definition: fact_card
    text_limits:
      headline: 64
    layout_rules:
      one_active_overlay: true
""".strip(),
        encoding="utf-8",
    )

    catalog = load_format_profiles(path)
    profile = catalog.profile("educational_explainer")

    assert profile is not None
    assert profile.content_mode == "education"
    assert profile.max_scene_density == "low"
    assert profile.allowed_jobs == ("headline", "definition", "chart", "watch_next")
    assert profile.preferred_patterns["definition"] == "fact_card"
    assert profile.text_limits.headline == 64
    assert profile.text_limits.fact_value == 42


def test_format_profile_catalog_rejects_duplicate_profile_ids() -> None:
    with pytest.raises(FormatProfileError, match="duplicate format profile id"):
        format_profile_catalog_from_dict(
            {
                "profiles": [
                    {"id": "reported_update", "content_mode": "news"},
                    {"id": "reported_update", "content_mode": "news"},
                ]
            }
        )


def test_format_profile_rejects_unknown_allowed_job() -> None:
    with pytest.raises(FormatProfileError, match="unknown job"):
        format_profile_catalog_from_dict(
            {
                "profiles": [
                    {
                        "id": "bad_profile",
                        "content_mode": "news",
                        "allowed_jobs": ["headline", "lower_third"],
                    }
                ]
            }
        )


def test_format_profile_rejects_unknown_preferred_pattern_job() -> None:
    with pytest.raises(FormatProfileError, match="unknown job type"):
        format_profile_catalog_from_dict(
            {
                "profiles": [
                    {
                        "id": "bad_profile",
                        "content_mode": "news",
                        "preferred_patterns": {"lower_third": "source_lower_third"},
                    }
                ]
            }
        )


def test_format_profile_rejects_unknown_text_limit() -> None:
    with pytest.raises(FormatProfileError, match="unknown text limit"):
        format_profile_catalog_from_dict(
            {
                "profiles": [
                    {
                        "id": "bad_profile",
                        "content_mode": "news",
                        "text_limits": {"paragraph": 120},
                    }
                ]
            }
        )


def test_load_builtin_format_profiles_rejects_unknown_catalog() -> None:
    with pytest.raises(FormatProfileError, match="unknown built-in format profile catalog"):
        load_builtin_format_profiles("missing")
