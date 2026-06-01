from obify.presentation.catalog import (
    PresentationCatalog,
    ScenePattern,
    StylePack,
    TemplateFamily,
)
from obify.presentation.models import PresentationPlan, ResolvedScenePresentation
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
