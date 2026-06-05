from obify.presentation.catalog import (
    PresentationCatalog,
    PatternProp,
    PatternProps,
    ScenePattern,
    StylePack,
    TemplateFamily,
)
from obify.presentation.communication import (
    CommunicationIntentPlan,
    CommunicationJob,
    SceneCommunicationIntent,
)
from obify.presentation.contract import build_presentation_contract
from obify.presentation.grammar import ChannelPresentationGrammar
from obify.presentation.layout import (
    EpisodeLayoutPlan,
    LayoutElement,
    LayoutPlan,
    LayoutZone,
    compile_episode_layout_plan,
)
from obify.presentation.loader import load_builtin_catalog
from obify.presentation.models import (
    PresentationPlan,
    ResolvedPresentationEvent,
    ResolvedScenePresentation,
)
from obify.presentation.planner import plan_presentation_jobs
from obify.presentation.profiles import FormatProfile, load_builtin_format_profiles
from obify.presentation.qa import check_presentation_quality


def test_quality_report_accepts_registered_complete_plan() -> None:
    report = check_presentation_quality(
        _plan(),
        _catalog(),
        scene_ids=("scene-01",),
    )

    assert report.ok
    assert report.summary() == "OK: presentation plan is ready"
    assert report.to_dict()["issues"] == []


def test_quality_report_flags_unknown_scene_pattern_and_variant() -> None:
    plan = PresentationPlan(
        version=1,
        template_family="documentary",
        style_pack="footnoted",
        seed="episode-01",
        scenes=(
            ResolvedScenePresentation(
                scene_id="scene-unknown",
                pattern="missing",
                variant="default",
            ),
            ResolvedScenePresentation(
                scene_id="scene-02",
                pattern="archive_focus",
                variant="missing",
            ),
        ),
    )

    report = check_presentation_quality(
        plan,
        _catalog(),
        scene_ids=("scene-01", "scene-02"),
    )

    assert not report.ok
    assert {issue.check for issue in report.errors} == {
        "scene_reference",
        "pattern",
        "variant",
    }
    assert [issue.scene_id for issue in report.warnings] == ["scene-01"]


def test_quality_report_flags_pattern_outside_selected_family() -> None:
    catalog = PresentationCatalog(
        patterns=(
            ScenePattern(id="archive_focus", variants=("slow_push",)),
            ScenePattern(id="kinetic_quote", variants=("centered",)),
        ),
        template_families=(
            TemplateFamily(id="documentary", patterns=("archive_focus",)),
        ),
        style_packs=(
            StylePack(id="footnoted", template_families=("documentary",)),
        ),
    )
    plan = PresentationPlan(
        version=1,
        template_family="documentary",
        style_pack="footnoted",
        seed="episode-01",
        scenes=(
            ResolvedScenePresentation(
                scene_id="scene-01",
                pattern="kinetic_quote",
                variant="centered",
            ),
        ),
    )

    report = check_presentation_quality(plan, catalog)

    assert not report.ok
    assert report.errors[0].check == "pattern"


def test_quality_report_accepts_registered_news_native_event() -> None:
    catalog = PresentationCatalog(
        patterns=(
            ScenePattern(id="full_frame_visual", variants=("lead_visual",)),
            ScenePattern(
                id="fact_card",
                variants=("measured_fact",),
                props=PatternProps(
                    fields={
                        "value": PatternProp(type="number_or_string", required=True),
                    }
                ),
            ),
        ),
        template_families=(
            TemplateFamily(id="news", patterns=("full_frame_visual", "fact_card")),
        ),
        style_packs=(StylePack(id="news_editorial", template_families=("news",)),),
    )
    plan = PresentationPlan(
        version=1,
        template_family="news",
        style_pack="news_editorial",
        seed="news-01",
        scenes=(
            ResolvedScenePresentation(
                scene_id="scene-01",
                pattern="full_frame_visual",
                variant="lead_visual",
            ),
        ),
        events=(
            ResolvedPresentationEvent(
                id="fact-01",
                scene_id="scene-01",
                component="fact_card",
                from_frame=0,
                duration_in_frames=120,
                props={"value": "7.2%"},
            ),
        ),
    )

    assert check_presentation_quality(plan, catalog).ok


def test_quality_report_rejects_news_event_outside_selected_family() -> None:
    catalog = PresentationCatalog(
        patterns=(
            ScenePattern(id="full_frame_visual", variants=("lead_visual",)),
            ScenePattern(id="fact_card", variants=("measured_fact",)),
        ),
        template_families=(TemplateFamily(id="news", patterns=("full_frame_visual",)),),
        style_packs=(StylePack(id="news_editorial", template_families=("news",)),),
    )
    plan = PresentationPlan(
        version=1,
        template_family="news",
        style_pack="news_editorial",
        seed="news-01",
        scenes=(
            ResolvedScenePresentation(
                scene_id="scene-01",
                pattern="full_frame_visual",
                variant="lead_visual",
            ),
        ),
        events=(
            ResolvedPresentationEvent(
                id="fact-01",
                scene_id="scene-01",
                component="fact_card",
                from_frame=0,
                duration_in_frames=120,
            ),
        ),
    )

    report = check_presentation_quality(plan, catalog)

    assert not report.ok
    assert report.errors[0].check == "event_component"


def test_quality_report_accepts_clean_operating_contract() -> None:
    intent = _contract_intent()
    profile = _profile()
    grammar = ChannelPresentationGrammar(density="medium", max_active_overlays=1)
    draft = plan_presentation_jobs(intent, profile, grammar)
    layout = compile_episode_layout_plan(draft, intent, profile)
    contract = build_presentation_contract(intent, profile, grammar, draft, layout)

    report = check_presentation_quality(
        _news_plan(),
        load_builtin_catalog("news"),
        scene_ids=("scene-01",),
        contract=contract,
    )

    assert report.ok
    assert not report.errors
    assert not report.warnings


def test_quality_report_warns_only_on_critical_deferred_jobs() -> None:
    intent = _contract_intent()
    profile = _profile()
    grammar = ChannelPresentationGrammar(density="medium", max_active_overlays=1)
    draft = plan_presentation_jobs(intent, profile, grammar)
    layout = EpisodeLayoutPlan(
        version=1,
        width=1920,
        height=1080,
        scenes=(
            LayoutPlan(
                version=1,
                width=1920,
                height=1080,
                scene_id="scene-01",
                zones=(LayoutZone("source", 100, 100, 500, 80, "source"),),
                elements=(
                    LayoutElement(
                        id="source",
                        scene_id="scene-01",
                        job_id="source",
                        component="source_lower_third",
                        zone_id="source",
                    ),
                ),
                deferred_job_ids=("headline",),
            ),
        ),
    )
    contract = build_presentation_contract(intent, profile, grammar, draft, layout)

    report = check_presentation_quality(
        _news_plan(),
        load_builtin_catalog("news"),
        scene_ids=("scene-01",),
        contract=contract,
    )

    assert report.ok
    assert [issue.check for issue in report.warnings] == ["layout_deferred_critical_jobs"]


def test_quality_report_rejects_operating_contract_collisions() -> None:
    intent = _contract_intent()
    profile = _profile()
    grammar = ChannelPresentationGrammar(density="medium", max_active_overlays=2)
    draft = plan_presentation_jobs(intent, profile, grammar)
    bad_layout = EpisodeLayoutPlan(
        version=1,
        width=1920,
        height=1080,
        scenes=(
            LayoutPlan(
                version=1,
                width=1920,
                height=1080,
                scene_id="scene-01",
                zones=(
                    LayoutZone("a", 100, 100, 500, 240, "primary"),
                    LayoutZone("b", 120, 120, 500, 240, "source"),
                ),
                elements=(
                    LayoutElement(
                        id="headline",
                        scene_id="scene-01",
                        job_id="headline",
                        component="headline_card",
                        zone_id="a",
                    ),
                    LayoutElement(
                        id="source",
                        scene_id="scene-01",
                        job_id="source",
                        component="source_lower_third",
                        zone_id="b",
                    ),
                ),
            ),
        ),
    )
    contract = build_presentation_contract(intent, profile, grammar, draft, bad_layout)

    report = check_presentation_quality(
        _news_plan(),
        load_builtin_catalog("news"),
        scene_ids=("scene-01",),
        contract=contract,
    )

    assert not report.ok
    assert [issue.check for issue in report.errors] == ["layout_collision"]


def test_quality_report_rejects_overlapping_timed_overlays_in_separate_zones() -> None:
    intent = _contract_intent()
    profile = _profile()
    grammar = ChannelPresentationGrammar(density="medium", max_active_overlays=1)
    draft = plan_presentation_jobs(intent, profile, grammar)
    bad_layout = EpisodeLayoutPlan(
        version=1,
        width=1920,
        height=1080,
        scenes=(
            LayoutPlan(
                version=1,
                width=1920,
                height=1080,
                scene_id="scene-01",
                zones=(
                    LayoutZone("source", 96, 929, 653, 76, "source"),
                    LayoutZone("top_right", 1306, 86, 518, 216, "callout"),
                ),
                elements=(
                    LayoutElement(
                        id="source",
                        scene_id="scene-01",
                        job_id="source",
                        component="source_lower_third",
                        zone_id="source",
                        metadata={
                            "timed_overlay": True,
                            "from_frame": 100,
                            "duration_in_frames": 120,
                        },
                    ),
                    LayoutElement(
                        id="fact",
                        scene_id="scene-01",
                        job_id="headline",
                        component="fact_card",
                        zone_id="top_right",
                        metadata={
                            "timed_overlay": True,
                            "from_frame": 180,
                            "duration_in_frames": 90,
                        },
                    ),
                ),
            ),
        ),
    )
    contract = build_presentation_contract(intent, profile, grammar, draft, bad_layout)

    report = check_presentation_quality(
        _news_plan(),
        load_builtin_catalog("news"),
        scene_ids=("scene-01",),
        contract=contract,
    )

    assert not report.ok
    assert [issue.check for issue in report.errors] == ["layout_active_overlay_overlap"]


def _plan() -> PresentationPlan:
    return PresentationPlan(
        version=1,
        template_family="documentary",
        style_pack="footnoted",
        seed="episode-01",
        scenes=(
            ResolvedScenePresentation(
                scene_id="scene-01",
                pattern="archive_focus",
                variant="slow_push",
            ),
        ),
    )


def _catalog() -> PresentationCatalog:
    return PresentationCatalog(
        patterns=(
            ScenePattern(
                id="archive_focus",
                variants=("slow_push", "captioned"),
            ),
        ),
        template_families=(
            TemplateFamily(id="documentary", patterns=("archive_focus",)),
        ),
        style_packs=(
            StylePack(id="footnoted", template_families=("documentary",)),
        ),
    )


def _profile() -> FormatProfile:
    profile = load_builtin_format_profiles("news").profile("reported_update")
    assert profile is not None
    return profile


def _contract_intent() -> CommunicationIntentPlan:
    return CommunicationIntentPlan(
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
                        text="Control follows the company",
                    ),
                    CommunicationJob(
                        id="source",
                        type="source_citation",
                        priority="secondary",
                        text="Reuters: Commerce guidance update",
                        source_ids=("source_29",),
                    ),
                ),
            ),
        ),
    )


def _news_plan() -> PresentationPlan:
    return PresentationPlan(
        version=1,
        template_family="news",
        style_pack="news_editorial",
        seed="episode-01",
        scenes=(
            ResolvedScenePresentation(
                scene_id="scene-01",
                pattern="headline_card",
                variant="developing_headline",
                props={"title": "Control follows the company"},
            ),
        ),
    )
