import pytest

from obify.presentation.loader import load_builtin_catalog
from obify.renderers.remotion.registry_contract import (
    RemotionRegistryContractError,
    assert_catalog_alignment,
    assert_operating_contract_alignment,
    assert_plan_alignment,
    load_remotion_registry_contract,
    validate_catalog_alignment,
    validate_operating_contract_alignment,
    validate_plan_alignment,
)


def test_builtin_presentation_catalogs_align_with_remotion_registry_contract() -> None:
    for family in ("documentary", "news", "storytelling"):
        catalog = load_builtin_catalog(family)

        assert validate_catalog_alignment(catalog, family) == []
        assert_catalog_alignment(catalog, family)


def test_plan_alignment_accepts_supported_patterns() -> None:
    plan = {
        "template_family": "news",
        "scenes": [
            {"scene_id": "headline", "pattern": "headline_card"},
            {"scene_id": "context", "pattern": "map_focus"},
            {"scene_id": "quote", "pattern": "kinetic_quote"},
        ],
    }

    assert validate_plan_alignment(plan) == []
    assert_plan_alignment(plan)


def test_plan_alignment_rejects_unsupported_pattern() -> None:
    plan = {
        "template_family": "storytelling",
        "scenes": [
            {"scene_id": "scene-01", "pattern": "simple_chart"},
        ],
    }

    errors = validate_plan_alignment(plan)

    assert len(errors) == 1
    assert "simple_chart" in errors[0]
    with pytest.raises(RemotionRegistryContractError, match="simple_chart"):
        assert_plan_alignment(plan)


def test_plan_alignment_rejects_unsupported_event_component() -> None:
    plan = {
        "template_family": "news",
        "scenes": [
            {"scene_id": "scene-01", "pattern": "headline_card"},
        ],
        "events": [
            {"id": "event-01", "scene_id": "scene-01", "component": "unregistered_card"},
        ],
    }

    errors = validate_plan_alignment(plan)

    assert len(errors) == 1
    assert "unregistered_card" in errors[0]
    with pytest.raises(RemotionRegistryContractError, match="unregistered_card"):
        assert_plan_alignment(plan)


def test_operating_contract_alignment_is_data_driven_for_new_registered_components() -> None:
    contract = load_remotion_registry_contract()
    contract["families"]["news"]["patterns"]["stock_sentiment_card"] = {
        "id": "stock_sentiment_card",
        "label": "Stock Sentiment Card",
        "purpose": "Summarize market reaction with a compact stock kit element.",
        "variants": ["price_reaction"],
        "requiredProps": ["ticker"],
        "optionalProps": ["price", "change"],
        "supportedAssetKinds": ["still", "motion", "video"],
        "previewFrames": [36],
        "quality": {
            "textSafeArea": "title-safe",
            "motionSafety": "moderate",
            "minimumContrast": "high",
            "requiresMedia": False,
        },
    }
    operating_contract = {
        "version": 1,
        "content_mode": "news",
        "format_profile": "market_brief",
        "draft": {
            "scenes": [
                {
                    "scene_id": "scene-01",
                    "decisions": [
                        {"component": "stock_sentiment_card", "status": "visible"},
                    ],
                }
            ]
        },
        "layout": {
            "version": 1,
            "width": 1920,
            "height": 1080,
            "scenes": [
                {
                    "scene_id": "scene-01",
                    "elements": [
                        {"component": "stock_sentiment_card", "zone_id": "top_right"},
                    ],
                }
            ],
        },
    }

    assert validate_operating_contract_alignment(
        operating_contract,
        render_family="news",
        contract=contract,
    ) == []
    assert_operating_contract_alignment(
        operating_contract,
        render_family="news",
        contract=contract,
    )


def test_operating_contract_alignment_rejects_unregistered_layout_components() -> None:
    operating_contract = {
        "version": 1,
        "content_mode": "news",
        "format_profile": "reported_update",
        "layout": {
            "version": 1,
            "width": 1920,
            "height": 1080,
            "scenes": [
                {
                    "scene_id": "scene-01",
                    "elements": [
                        {"component": "mystery_overlay", "zone_id": "top_right"},
                    ],
                }
            ],
        },
    }

    errors = validate_operating_contract_alignment(operating_contract, render_family="news")

    assert len(errors) == 1
    assert "mystery_overlay" in errors[0]
    with pytest.raises(RemotionRegistryContractError, match="mystery_overlay"):
        assert_operating_contract_alignment(operating_contract, render_family="news")


def test_catalog_alignment_reports_missing_remotion_family_contract() -> None:
    catalog = load_builtin_catalog("documentary")
    contract = load_remotion_registry_contract()
    contract["families"].pop("documentary")

    errors = validate_catalog_alignment(catalog, "documentary", contract=contract)

    assert errors == ["Remotion registry does not define template family 'documentary'"]


def test_news_registry_exposes_draft_visual_first_stock_contracts() -> None:
    contract = load_remotion_registry_contract()
    news_patterns = contract["families"]["news"]["patterns"]

    full_visual = news_patterns["full_frame_visual"]
    assert full_visual["label"] == "Visual-First News Report"
    assert full_visual["stock"]["approvalStage"] == "draft"
    assert full_visual["stock"]["assetPriority"] == "primary"
    assert full_visual["stock"]["overlayCoverage"]["maxPercent"] <= 12
    assert "StaggeredMotion" in full_visual["stock"]["motion"]["remotionBits"]

    annotated = news_patterns["comparison_card"]
    assert annotated["label"] == "Annotated Evidence"
    assert annotated["stock"]["textLimits"]["maxCallouts"] == 3
    assert annotated["quality"]["requiresMedia"] is True

    source = news_patterns["source_lower_third"]
    assert source["label"] == "Source Proof Frame"
    assert "full_width_lower_third" in source["stock"]["overlayCoverage"]["avoidZones"]

    market = news_patterns["simple_chart"]
    assert market["label"] == "Market / Tech Read"
    assert "finance" in market["stock"]["genreFit"]
    assert "AnimatedCounter" in market["stock"]["motion"]["remotionBits"]
