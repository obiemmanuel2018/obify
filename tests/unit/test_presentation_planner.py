import pytest

from obify.presentation.communication import (
    CommunicationIntentPlan,
    CommunicationJob,
    SceneCommunicationIntent,
)
from obify.presentation.grammar import ChannelPresentationGrammar
from obify.presentation.planner import PresentationPlannerError, plan_presentation_jobs
from obify.presentation.profiles import FormatProfile, load_builtin_format_profiles


def _profile(profile_id: str = "reported_update"):
    profile = load_builtin_format_profiles("news").profile(profile_id)
    assert profile is not None
    return profile


def test_planner_limits_visible_jobs_for_restrained_news() -> None:
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="reported_update",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                purpose="Open the verified headline.",
                jobs=(
                    CommunicationJob(
                        id="headline",
                        type="headline",
                        priority="primary",
                        text="Control Follows the Company",
                    ),
                    CommunicationJob(
                        id="source",
                        type="source_citation",
                        priority="secondary",
                        source_ids=("source_29",),
                    ),
                    CommunicationJob(
                        id="claim",
                        type="verified_claim",
                        priority="secondary",
                        claim_ids=("claim_29",),
                        source_ids=("source_29",),
                    ),
                ),
            ),
        ),
    )

    draft = plan_presentation_jobs(
        intent,
        _profile(),
        ChannelPresentationGrammar(
            density="low_to_medium",
            max_active_overlays=1,
        ),
    )

    scene = draft.scenes[0]
    assert scene.base_pattern == "headline_card"
    assert [(item.job_id, item.status, item.component, item.reason) for item in scene.decisions] == [
        ("headline", "visible", "headline_card", "primary_base"),
        ("source", "deferred", "source_lower_third", "density_limit"),
        ("claim", "deferred", "fact_card", "density_limit"),
    ]


def test_planner_allows_two_visible_jobs_when_profile_and_grammar_allow_it() -> None:
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="reported_update",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                jobs=(
                    CommunicationJob(id="headline", type="headline", priority="primary"),
                    CommunicationJob(
                        id="source",
                        type="source_citation",
                        priority="secondary",
                        source_ids=("source_29",),
                    ),
                    CommunicationJob(
                        id="claim",
                        type="verified_claim",
                        priority="secondary",
                        claim_ids=("claim_29",),
                        source_ids=("source_29",),
                    ),
                ),
            ),
        ),
    )

    draft = plan_presentation_jobs(
        intent,
        FormatProfile(
            id="reported_update",
            content_mode="news",
            max_active_overlays=2,
            allowed_jobs=("headline", "source_citation", "verified_claim"),
            preferred_patterns={
                "headline": "headline_card",
                "source_citation": "source_lower_third",
                "verified_claim": "fact_card",
            },
            preferred_jobs_per_scene=2,
        ),
        ChannelPresentationGrammar(
            density="medium",
            max_active_overlays=2,
        ),
    )

    scene = draft.scenes[0]
    assert [item.job_id for item in scene.visible] == ["headline", "source"]
    assert [item.job_id for item in scene.deferred] == ["claim"]


def test_planner_suppresses_jobs_not_allowed_by_profile() -> None:
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="breaking_update",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                jobs=(
                    CommunicationJob(id="headline", type="headline", priority="primary"),
                    CommunicationJob(id="market", type="market_metric", text="S&P 500"),
                ),
            ),
        ),
    )

    draft = plan_presentation_jobs(intent, _profile("breaking_update"))

    assert [(item.job_id, item.status, item.reason) for item in draft.scenes[0].decisions] == [
        ("headline", "visible", "primary_base"),
        ("market", "suppressed", "job_not_allowed"),
    ]


def test_planner_suppresses_verified_claim_without_source() -> None:
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="reported_update",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                jobs=(
                    CommunicationJob(id="headline", type="headline", priority="primary"),
                    CommunicationJob(
                        id="claim",
                        type="verified_claim",
                        claim_ids=("claim_29",),
                    ),
                ),
            ),
        ),
    )

    draft = plan_presentation_jobs(intent, _profile())

    assert draft.scenes[0].decisions[1].status == "suppressed"
    assert draft.scenes[0].decisions[1].reason == "missing_source"


def test_planner_promotes_market_metric_series_to_chart_component() -> None:
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="market_brief",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                purpose="Explain what moved markets after earnings guidance.",
                jobs=(
                    CommunicationJob(
                        id="market-series",
                        type="market_metric",
                        priority="primary",
                        text="Revenue, margin, and guidance moved together.",
                        props={
                            "items": [
                                "Revenue: 42",
                                "Margin: 31",
                                "Guidance: 58",
                            ]
                        },
                    ),
                ),
            ),
        ),
    )

    draft = plan_presentation_jobs(intent, _profile("market_brief"))

    decision = draft.scenes[0].decisions[0]
    assert draft.scenes[0].base_pattern == "simple_chart"
    assert decision.component == "simple_chart"
    assert decision.metadata["component_selection"]["reason"] == "numeric_market_metric"
    assert draft.metadata["news_tone"] == "finance"
    assert draft.scenes[0].metadata["channel_kind"] == "finance"


def test_planner_routes_location_claim_to_map_component() -> None:
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="policy_analysis",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                purpose="Locate the route affected by the new export controls.",
                jobs=(
                    CommunicationJob(
                        id="route-claim",
                        type="verified_claim",
                        priority="primary",
                        text="The route under review crosses the northern port.",
                        claim_ids=("claim_1",),
                        source_ids=("source_1",),
                        props={"location": "Northern port route"},
                    ),
                ),
            ),
        ),
    )

    draft = plan_presentation_jobs(intent, _profile("policy_analysis"))

    decision = draft.scenes[0].decisions[0]
    assert draft.scenes[0].base_pattern == "map_focus"
    assert decision.component == "map_focus"
    assert decision.metadata["component_selection"]["reason"] == "location_claim"


def test_planner_routes_tech_feature_comparison_to_comparison_component() -> None:
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="review",
        format_profile="tech_review",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                purpose="Compare the new chip feature against the prior model.",
                jobs=(
                    CommunicationJob(
                        id="feature-comparison",
                        type="product_feature",
                        priority="primary",
                        text="New model compared with the prior chip.",
                        props={"items": ["Prior chip: 42 TOPS", "New chip: 73 TOPS"]},
                    ),
                ),
            ),
        ),
    )

    draft = plan_presentation_jobs(intent, _profile("tech_review"))

    decision = draft.scenes[0].decisions[0]
    assert draft.scenes[0].base_pattern == "comparison_card"
    assert decision.component == "comparison_card"
    assert decision.metadata["component_selection"]["reason"] == "product_comparison"
    assert draft.metadata["news_tone"] == "review"
    assert draft.scenes[0].metadata["content_profile"] == "review"


def test_planner_rejects_mismatched_profile() -> None:
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="reported_update",
    )

    with pytest.raises(PresentationPlannerError, match="format_profile does not match"):
        plan_presentation_jobs(intent, _profile("breaking_update"))


def test_planner_serializes_draft() -> None:
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="reported_update",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                jobs=(CommunicationJob(id="headline", type="headline", priority="primary"),),
            ),
        ),
    )

    draft = plan_presentation_jobs(intent, _profile())

    assert draft.to_dict()["scenes"][0]["decisions"][0] == {
        "job_id": "headline",
        "scene_id": "scene-01",
        "job_type": "headline",
        "status": "visible",
        "priority": "primary",
        "component": "headline_card",
        "reason": "primary_base",
    }
