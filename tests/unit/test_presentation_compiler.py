import json
from pathlib import Path

import pytest

from obify.presentation.artifacts import write_presentation_artifacts
from obify.presentation.catalog import (
    PresentationCatalog,
    ScenePattern,
    StylePack,
    TemplateFamily,
)
from obify.presentation.compiler import (
    PresentationCompilerError,
    compile_presentation_plan,
)
from obify.presentation.history import (
    PresentationHistory,
    PresentationHistoryEntry,
    load_presentation_history,
    write_presentation_history,
)
from obify.presentation.loader import load_builtin_catalog
from obify.presentation.models import (
    EpisodeTreatment,
    PresentationIntent,
    PresentationPlan,
    ResolvedPresentationEvent,
    ResolvedScenePresentation,
    ScenePresentationIntent,
)
from obify.presentation.qa import check_presentation_quality


def test_compiler_is_reproducible_for_same_inputs_and_seed() -> None:
    intent = _intent(
        ScenePresentationIntent(scene_id="scene-01"),
        ScenePresentationIntent(scene_id="scene-02"),
    )
    catalog = load_builtin_catalog()

    first = compile_presentation_plan(intent, catalog, seed="episode-01")
    second = compile_presentation_plan(intent, catalog, seed="episode-01")

    assert first.to_dict() == second.to_dict()


def test_compiler_uses_asset_fallback_and_records_resolution() -> None:
    intent = _intent(
        ScenePresentationIntent(scene_id="scene-01", pattern="kinetic_quote"),
    )

    plan = compile_presentation_plan(intent, load_builtin_catalog(), seed="episode-01")

    scene = plan.scenes[0]
    assert scene.pattern == "full_frame_visual"
    assert scene.metadata["requested_pattern"] == "kinetic_quote"
    assert scene.metadata["resolution"] == "asset_fallback"


def test_compiler_uses_documentary_native_pattern_variants() -> None:
    intent = _intent(
        ScenePresentationIntent(
            scene_id="scene-01",
            pattern="kinetic_quote",
        ),
    )

    plan = compile_presentation_plan(
        intent,
        load_builtin_catalog(),
        scene_assets={"scene-01": ("quote",)},
        seed="episode-01",
    )

    scene = plan.scenes[0]
    assert scene.pattern == "kinetic_quote"
    assert scene.variant in {
        "centered_statement",
        "attributed_pull_quote",
        "line_by_line_reveal",
        "word_blur_reveal",
        "attributed_character_reveal",
    }


def test_compiler_avoids_immediate_pattern_repeat_when_alternative_exists() -> None:
    intent = _intent(
        ScenePresentationIntent(scene_id="scene-01", pattern="full_frame_visual"),
        ScenePresentationIntent(scene_id="scene-02", pattern="full_frame_visual"),
    )
    scene_assets = {"scene-01": ("still",), "scene-02": ("still",)}

    plan = compile_presentation_plan(
        intent,
        load_builtin_catalog(),
        scene_assets=scene_assets,
        seed="episode-01",
    )

    assert plan.scenes[0].pattern == "full_frame_visual"
    assert plan.scenes[1].pattern != "full_frame_visual"
    assert plan.scenes[1].metadata["resolution"] == "variation_fallback"


def test_compiler_prefers_pattern_less_used_in_recent_history() -> None:
    history = PresentationHistory(
        entries=(
            PresentationHistoryEntry(
                episode_id="previous",
                patterns=("full_frame_visual", "full_frame_visual", "full_frame_visual"),
            ),
        )
    )

    plan = compile_presentation_plan(
        _intent(ScenePresentationIntent(scene_id="scene-01")),
        load_builtin_catalog(),
        scene_assets={"scene-01": ("still",)},
        history=history,
        seed="episode-01",
    )

    assert plan.scenes[0].pattern != "full_frame_visual"


def test_compiler_penalizes_overused_requested_pattern_when_alternative_exists() -> None:
    history = PresentationHistory(
        entries=(
            PresentationHistoryEntry("episode-01", ("full_frame_visual",)),
            PresentationHistoryEntry("episode-02", ("full_frame_visual",)),
        )
    )

    plan = compile_presentation_plan(
        _intent(ScenePresentationIntent(
            scene_id="scene-01",
            pattern="full_frame_visual",
        )),
        load_builtin_catalog(),
        scene_assets={"scene-01": ("still",)},
        history=history,
        seed="episode-03",
    )

    assert plan.scenes[0].pattern != "full_frame_visual"
    assert plan.scenes[0].metadata["resolution"] == "variation_fallback"


def test_compiler_honors_per_episode_pattern_limit() -> None:
    catalog = PresentationCatalog(
        patterns=(
            ScenePattern(
                id="limited",
                variants=("default",),
                metadata={"max_uses_per_episode": 1},
            ),
            ScenePattern(id="fallback", variants=("default",)),
        ),
        template_families=(
            TemplateFamily(id="documentary", patterns=("limited", "fallback")),
        ),
        style_packs=(
            StylePack(id="editorial", template_families=("documentary",)),
        ),
    )
    intent = PresentationIntent(
        version=1,
        treatment=EpisodeTreatment(
            template_family="documentary",
            style_pack="editorial",
        ),
        scenes=(
            ScenePresentationIntent(scene_id="scene-01", pattern="limited"),
            ScenePresentationIntent(scene_id="scene-02", pattern="limited"),
        ),
    )

    plan = compile_presentation_plan(intent, catalog, seed="episode-01")

    assert [scene.pattern for scene in plan.scenes] == ["limited", "fallback"]


def test_compiler_rejects_incompatible_style_pack() -> None:
    catalog = PresentationCatalog(
        patterns=(ScenePattern(id="default", variants=("still",)),),
        template_families=(
            TemplateFamily(id="documentary", patterns=("default",)),
            TemplateFamily(id="shorts", patterns=("default",)),
        ),
        style_packs=(StylePack(id="shorts-pack", template_families=("shorts",)),),
    )
    intent = PresentationIntent(
        version=1,
        treatment=EpisodeTreatment(
            template_family="documentary",
            style_pack="shorts-pack",
        ),
    )

    with pytest.raises(PresentationCompilerError, match="does not support"):
        compile_presentation_plan(intent, catalog, seed="episode-01")


def test_artifacts_and_history_are_written_as_inspectable_json(tmp_path: Path) -> None:
    intent = _intent(ScenePresentationIntent(scene_id="scene-01"))
    catalog = load_builtin_catalog()
    plan = compile_presentation_plan(intent, catalog, seed="episode-01")
    report = check_presentation_quality(plan, catalog, scene_ids=("scene-01",))

    paths = write_presentation_artifacts(
        tmp_path / "cache" / "presentation",
        intent=intent,
        plan=plan,
        qa=report,
    )
    history_path = tmp_path / "presentation" / "history.json"
    write_presentation_history(
        PresentationHistory().with_plan("episode-01", plan),
        history_path,
    )

    assert [path.name for path in paths] == ["intent.json", "plan.json", "qa.json"]
    assert json.loads(paths[1].read_text(encoding="utf-8"))["seed"] == "episode-01"
    assert json.loads(paths[2].read_text(encoding="utf-8"))["ok"] is True
    assert load_presentation_history(history_path).entries[0].episode_id == "episode-01"


def test_presentation_plan_serializes_resolved_events() -> None:
    plan = PresentationPlan(
        version=1,
        template_family="documentary",
        style_pack="documentary_editorial",
        seed="episode-01",
        scenes=(
            ResolvedScenePresentation(
                scene_id="scene-01",
                pattern="full_frame_visual",
                variant="slow_push",
            ),
        ),
        events=(
            ResolvedPresentationEvent(
                id="scene-01-event-01",
                scene_id="scene-01",
                component="evidence_split",
                from_frame=90,
                duration_in_frames=150,
                props={"headline": "Why This Story Still Hurts"},
            ),
        ),
    )

    assert plan.to_dict()["events"][0] == {
        "id": "scene-01-event-01",
        "scene_id": "scene-01",
        "component": "evidence_split",
        "from_frame": 90,
        "duration_in_frames": 150,
        "props": {"headline": "Why This Story Still Hurts"},
        "metadata": {},
    }


def test_quality_report_warns_about_manual_policy_violations() -> None:
    catalog = load_builtin_catalog()
    intent = _intent(
        ScenePresentationIntent(scene_id="scene-01", pattern="full_frame_visual"),
        ScenePresentationIntent(scene_id="scene-02", pattern="full_frame_visual"),
    )
    plan = compile_presentation_plan(
        intent,
        catalog,
        seed="episode-01",
    )
    repeated_plan = plan.__class__(
        version=plan.version,
        template_family=plan.template_family,
        style_pack=plan.style_pack,
        seed=plan.seed,
        scenes=(plan.scenes[0], plan.scenes[0].__class__(
            scene_id="scene-02",
            pattern=plan.scenes[0].pattern,
            variant=plan.scenes[0].variant,
        )),
    )

    report = check_presentation_quality(repeated_plan, catalog)

    assert report.ok
    assert report.warnings[0].check == "pattern_repeat"


def _intent(*scenes: ScenePresentationIntent) -> PresentationIntent:
    return PresentationIntent(
        version=1,
        treatment=EpisodeTreatment(
            template_family="documentary",
            style_pack="documentary_editorial",
        ),
        scenes=tuple(scenes),
    )
