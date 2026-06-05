from obify.presentation.communication import (
    CommunicationIntentPlan,
    CommunicationJob,
    SceneCommunicationIntent,
)
from obify.presentation.grammar import ChannelPresentationGrammar
from obify.presentation.layout import (
    boxes_overlap,
    compile_episode_layout_plan,
    compile_layout_plan,
)
from obify.presentation.planner import plan_presentation_jobs
from obify.presentation.profiles import FormatProfile, TextLimits, load_builtin_format_profiles


def _profile(profile_id: str = "reported_update"):
    profile = load_builtin_format_profiles("news").profile(profile_id)
    assert profile is not None
    return profile


def test_layout_compiler_keeps_restrained_news_open_clean() -> None:
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="reported_update",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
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
                        text="Al Jazeera report citing Commerce/BIS guidance.",
                        source_ids=("source_29",),
                    ),
                    CommunicationJob(
                        id="claim",
                        type="verified_claim",
                        priority="secondary",
                        text="US AI-chip controls intensify.",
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
        ChannelPresentationGrammar(density="low_to_medium", max_active_overlays=1),
    )

    layout = compile_layout_plan(draft, intent, _profile(), scene_id="scene-01")

    assert [(item.job_id, item.zone_id) for item in layout.elements] == [
        ("headline", "headline_main"),
    ]
    assert layout.deferred_job_ids == ("source", "claim")


def test_layout_compiler_places_visible_jobs_without_collisions() -> None:
    profile = FormatProfile(
        id="reported_update",
        content_mode="news",
        max_active_overlays=3,
        allowed_jobs=("headline", "source_citation", "verified_claim"),
        preferred_patterns={
            "headline": "headline_card",
            "source_citation": "source_lower_third",
            "verified_claim": "fact_card",
        },
        preferred_jobs_per_scene=3,
    )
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
        profile,
        ChannelPresentationGrammar(density="medium", max_active_overlays=3),
    )

    layout = compile_layout_plan(draft, intent, profile, scene_id="scene-01")
    zones = {zone.id: zone for zone in layout.zones}
    boxes = [zones[element.zone_id].box for element in layout.elements]

    assert [item.job_id for item in layout.elements] == ["headline", "source", "claim"]
    for index, first in enumerate(boxes):
        for second in boxes[index + 1 :]:
            assert not boxes_overlap(first, second, padding=16)


def test_layout_compiler_places_timed_deferred_jobs_in_active_windows() -> None:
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
                        id="source-a",
                        type="source_citation",
                        priority="secondary",
                        text="First source",
                        source_ids=("source-a",),
                        metadata={"from_frame": 30, "duration_in_frames": 60},
                    ),
                    CommunicationJob(
                        id="source-b",
                        type="source_citation",
                        priority="secondary",
                        text="Second source",
                        source_ids=("source-b",),
                        metadata={"from_frame": 120, "duration_in_frames": 60},
                    ),
                ),
            ),
        ),
    )
    draft = plan_presentation_jobs(
        intent,
        _profile(),
        ChannelPresentationGrammar(density="low_to_medium", max_active_overlays=1),
    )

    layout = compile_layout_plan(draft, intent, _profile(), scene_id="scene-01")

    timed = [item for item in layout.elements if item.metadata.get("timed_overlay")]
    assert [item.job_id for item in timed] == ["source-a", "source-b"]
    assert [item.zone_id for item in timed] == ["source_tag", "source_tag"]
    assert timed[0].metadata["from_frame"] == 30
    assert layout.deferred_job_ids == ()


def test_layout_compiler_defers_overlapping_timed_jobs_when_one_active_overlay() -> None:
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
                        id="claim-a",
                        type="verified_claim",
                        priority="secondary",
                        text="China HQ can trigger chip licensing",
                        claim_ids=("claim-a",),
                        source_ids=("source-a",),
                        metadata={"from_frame": 90, "duration_in_frames": 120},
                    ),
                    CommunicationJob(
                        id="claim-b",
                        type="verified_claim",
                        priority="secondary",
                        text="China parent can trigger chip licensing",
                        claim_ids=("claim-b",),
                        source_ids=("source-b",),
                        metadata={"from_frame": 150, "duration_in_frames": 120},
                    ),
                ),
            ),
        ),
    )
    draft = plan_presentation_jobs(
        intent,
        _profile(),
        ChannelPresentationGrammar(density="low_to_medium", max_active_overlays=1),
    )

    layout = compile_layout_plan(draft, intent, _profile(), scene_id="scene-01")

    timed = [item for item in layout.elements if item.metadata.get("timed_overlay")]
    assert [item.job_id for item in timed] == ["claim-a"]
    assert "claim-b" in layout.deferred_job_ids


def test_layout_compiler_truncates_long_text_with_metadata() -> None:
    profile = FormatProfile(
        id="reported_update",
        content_mode="news",
        max_active_overlays=1,
        allowed_jobs=("headline",),
        preferred_patterns={"headline": "headline_card"},
        preferred_jobs_per_scene=1,
        text_limits=TextLimits(headline=12),
    )
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="reported_update",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                jobs=(
                    CommunicationJob(
                        id="headline",
                        type="headline",
                        priority="primary",
                        text="This headline is deliberately too long",
                    ),
                ),
            ),
        ),
    )
    draft = plan_presentation_jobs(intent, profile)

    layout = compile_layout_plan(draft, intent, profile, scene_id="scene-01")
    element = layout.elements[0]

    assert element.text == "This head..."
    assert element.max_chars == 12
    assert element.truncated is True
    assert element.metadata["original_text_length"] == 38


def test_layout_compiler_shapes_chart_renderer_props() -> None:
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="market_brief",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                jobs=(
                    CommunicationJob(
                        id="market",
                        type="market_metric",
                        priority="primary",
                        text="Reported references by source",
                        props={
                            "items": [
                                {"label": "Witness", "value": 42},
                                {"label": "Archive", "value": 73},
                                {"label": "Court", "value": 58},
                            ],
                            "source": "Preview data",
                        },
                    ),
                ),
            ),
        ),
    )
    draft = plan_presentation_jobs(intent, _profile("market_brief"))

    layout = compile_layout_plan(draft, intent, _profile("market_brief"), scene_id="scene-01")
    element = layout.elements[0]

    assert element.component == "simple_chart"
    assert element.props["title"] == "Reported references by source"
    assert element.props["items"] == ["Witness: 42", "Archive: 73", "Court: 58"]
    assert element.props["source"] == "Preview data"
    assert element.metadata["props_shaper"] == "layout-props-v1"


def test_layout_compiler_shapes_map_location_props() -> None:
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="policy_analysis",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                jobs=(
                    CommunicationJob(
                        id="route",
                        type="verified_claim",
                        priority="primary",
                        text="Route under review",
                        claim_ids=("claim_1",),
                        source_ids=("source_1",),
                        props={"location": "Northern port route", "caption": "Export review path"},
                    ),
                ),
            ),
        ),
    )
    draft = plan_presentation_jobs(intent, _profile("policy_analysis"))

    layout = compile_layout_plan(draft, intent, _profile("policy_analysis"), scene_id="scene-01")
    element = layout.elements[0]

    assert element.component == "map_focus"
    assert element.props == {
        "location": "Northern port route",
        "caption": "Export review path",
    }


def test_layout_compiler_shapes_comparison_renderer_props() -> None:
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="review",
        format_profile="tech_review",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                jobs=(
                    CommunicationJob(
                        id="feature",
                        type="product_feature",
                        priority="primary",
                        text="Chip feature comparison",
                        props={
                            "items": [
                                "Prior chip: 42 TOPS",
                                "New chip: 73 TOPS",
                            ]
                        },
                    ),
                ),
            ),
        ),
    )
    draft = plan_presentation_jobs(intent, _profile("tech_review"))

    layout = compile_layout_plan(draft, intent, _profile("tech_review"), scene_id="scene-01")
    element = layout.elements[0]

    assert element.component == "comparison_card"
    assert element.props["title"] == "Chip feature comparison"
    assert element.props["items"] == ["Prior chip: 42 TOPS", "New chip: 73 TOPS"]
    assert layout.metadata["news_tone"] == "review"


def test_layout_compiler_shapes_source_renderer_props() -> None:
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="reported_update",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                jobs=(
                    CommunicationJob(
                        id="source",
                        type="source_citation",
                        priority="primary",
                        text="Reuters via Commerce/BIS",
                        source_ids=("source_1",),
                        props={"context": "Guidance cited in the update"},
                    ),
                ),
            ),
        ),
    )
    draft = plan_presentation_jobs(intent, _profile())

    layout = compile_layout_plan(draft, intent, _profile(), scene_id="scene-01")
    element = layout.elements[0]

    assert element.component == "source_lower_third"
    assert element.props["source"] == "Reuters via Commerce/BIS"
    assert element.props["context"] == "Guidance cited in the update"


def test_episode_layout_compiler_serializes_all_scenes() -> None:
    intent = CommunicationIntentPlan(
        version=1,
        content_mode="news",
        format_profile="reported_update",
        scenes=(
            SceneCommunicationIntent(
                scene_id="scene-01",
                jobs=(CommunicationJob(id="headline-1", type="headline", priority="primary"),),
            ),
            SceneCommunicationIntent(
                scene_id="scene-02",
                jobs=(CommunicationJob(id="headline-2", type="headline", priority="primary"),),
            ),
        ),
    )
    draft = plan_presentation_jobs(intent, _profile())

    layout = compile_episode_layout_plan(draft, intent, _profile())

    assert [scene.scene_id for scene in layout.scenes] == ["scene-01", "scene-02"]
    assert layout.scene("scene-02") is not None
    assert layout.to_dict()["scenes"][1]["elements"][0]["job_id"] == "headline-2"
    assert layout.to_dict()["metadata"]["news_tone"] == "general"
