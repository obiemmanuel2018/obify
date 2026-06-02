from obify.presentation.catalog import (
    PresentationCatalog,
    PatternProp,
    PatternProps,
    ScenePattern,
    StylePack,
    TemplateFamily,
)
from obify.presentation.models import (
    PresentationPlan,
    ResolvedPresentationEvent,
    ResolvedScenePresentation,
)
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
