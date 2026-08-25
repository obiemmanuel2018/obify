from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from obify.domain import (
    EpisodePlan,
    EpisodeStrategyBrief,
    PublishPackage,
    ScenePlan,
    ThumbnailConcept,
)
from obify.domain.script import ScriptPlan, ScriptSegment
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.stages.plan.packaging.upload_package_stage import UploadPackageStage
from obify.pipeline.stages.review.review_stage import ReviewStage
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.plan.strategy.handoff import strategy_handoff_metadata
from obify.quality.packaging_promise import (
    build_packaging_to_promise_report,
    packaging_to_promise_findings,
)
from obify.quality.publisher import PublishPackageError, build_publish_package_model


def test_aligned_package_preserves_selected_preview_and_script_payoff() -> None:
    report = build_packaging_to_promise_report(_state())

    assert report["status"] == "ready"
    assert report["ready"] is True
    assert report["score"] == 1.0
    assert report["issues"] == ()


def test_title_drift_blocks_selected_packaging_contract() -> None:
    state = _state()
    state = state.with_publish_package(
        replace(state.publish_package, title="My Quiet Morning Routine")
    )

    report = build_packaging_to_promise_report(state)

    assert report["status"] == "blocked"
    assert report["ready"] is False
    assert any(
        item["code"] == "title_direction_alignment"
        and item["severity"] == "error"
        for item in report["issues"]
    )


def test_missing_thumbnail_direction_blocks_package() -> None:
    state = _state()
    state = state.with_publish_package(
        replace(state.publish_package, thumbnail_concepts=())
    )

    report = build_packaging_to_promise_report(state)

    assert report["status"] == "blocked"
    assert any(
        item["code"] == "thumbnail_direction_present"
        for item in report["issues"]
    )


def test_repetitive_thumbnail_overlay_is_an_advisory() -> None:
    state = _state()
    state = state.with_publish_package(
        replace(
            state.publish_package,
            thumbnail_concepts=(
                ThumbnailConcept(
                    concept_id="thumb-repeat",
                    overlay_text="SALARY ABROAD FEELS SMALLER",
                    visual_direction="A payslip compressed by rent and transfer fees.",
                ),
            ),
        )
    )

    report = build_packaging_to_promise_report(state)

    assert report["status"] == "advisory"
    assert report["ready"] is True
    assert any(
        item["code"] == "title_thumbnail_complementarity"
        for item in report["issues"]
    )


def test_unfulfilled_script_promise_becomes_review_finding() -> None:
    state = replace(
        _state(),
        script=ScriptPlan(
            title="Why Your Salary Abroad Still Feels Smaller",
            segments=(
                ScriptSegment(
                    segment_id="segment-1",
                    scene_id="scene-1",
                    text="This episode discusses camera lenses and morning light.",
                ),
            ),
        ),
    )

    report = build_packaging_to_promise_report(state)
    findings = packaging_to_promise_findings(report)

    assert report["status"] == "advisory"
    assert any("pay off" in item.message for item in findings)


def test_manual_episode_without_selected_preview_is_unchanged() -> None:
    state = PipelineState(
        script=ScriptPlan(title="Manual episode"),
        publish_package=PublishPackage(
            episode_id="episode-001",
            title="Manual episode",
        ),
    )

    report = build_packaging_to_promise_report(state)

    assert report["status"] == "not_applicable"
    assert report["ready"] is True
    assert packaging_to_promise_findings(report) == ()


def test_upload_package_stage_persists_validation_report(tmp_path: Path) -> None:
    context = _context(tmp_path)
    state = replace(
        _state(),
        publish_package=None,
        episode=EpisodePlan(
            episode_id="episode-001",
            title="Why Your Salary Abroad Still Feels Smaller",
            channel_id="currency-gap",
        ),
        scenes=(
            ScenePlan(
                scene_id="scene-1",
                title="The hidden drain",
                narration="A bigger salary can still buy less after rent and transfer fees.",
            ),
        ),
    )

    result = UploadPackageStage().run(context, state)

    report = result.artifacts["packaging_to_promise_validation"]
    assert report["status"] == "ready"
    assert result.publish_package.metadata["packaging_promise_ready"] is True
    assert result.publish_package.title == "Why Your Salary Abroad Still Feels Smaller"
    assert len(result.publish_package.packaging_candidates) == 1
    assert len(result.publish_package.thumbnail_concepts) == 1
    assert result.publish_package.thumbnail_concepts[0].overlay_text == "WHERE DID IT GO?"
    assert result.artifacts["upload_package"]["packaging_promise_status"] == "ready"
    assert context.cache.plan_artifact(
        "packaging-to-promise-validation"
    ).exists()


def test_yaml_locked_package_rejects_missing_thumbnail_prompt(tmp_path: Path) -> None:
    context = PipelineContext(
        project_root=tmp_path / "episode",
        episode_id="episode-001",
        settings={
            "title": "Locked title",
            "publish": {"thumbnail": {"overlay_text": "LOCKED"}},
        },
    )

    with pytest.raises(PublishPackageError, match="thumbnail.prompt"):
        build_publish_package_model(
            context,
            replace(
                _state(),
                episode=EpisodePlan(
                    episode_id="episode-001",
                    title="Locked title",
                    channel_id="channel",
                ),
            ),
        )


def test_final_review_consumes_packaging_validation(tmp_path: Path) -> None:
    context = _context(tmp_path)
    state = _state()
    state = state.with_publish_package(
        replace(state.publish_package, title="My Quiet Morning Routine")
    )

    result = ReviewStage().run(context, state)

    assert result.review.metadata["packaging_promise_status"] == "blocked"
    assert result.review.metadata["packaging_promise_ready"] == "false"
    assert any(
        "selected title direction" in finding.message
        for finding in result.review.findings
    )
    assert context.cache.review_artifact(
        "packaging-to-promise-validation"
    ).exists()

def _state() -> PipelineState:
    strategy = _strategy()
    package = PublishPackage(
        episode_id="episode-001",
        title="Why Your Salary Abroad Still Feels Smaller",
        alternate_titles=("The Hidden Cost of a Bigger Salary Abroad",),
        thumbnail_concepts=(
            ThumbnailConcept(
                concept_id="thumb-1",
                overlay_text="THE HIDDEN DRAIN",
                visual_direction="A payslip squeezed between rent and transfer fees.",
                rationale="Adds the mechanism while the title names the lived contradiction.",
            ),
        ),
        metadata=strategy_handoff_metadata(strategy),
    )
    return PipelineState(
        script=ScriptPlan(
            title=package.title,
            synopsis="Why a higher salary abroad can still leave less usable money.",
            segments=(
                ScriptSegment(
                    segment_id="segment-1",
                    scene_id="scene-1",
                    text=(
                        "A bigger salary abroad can still feel smaller after rent, "
                        "transfer fees, and exchange-rate losses reduce usable money."
                    ),
                ),
            ),
        ),
        publish_package=package,
        artifacts={"episode_strategy_brief": strategy},
    )


def _strategy() -> EpisodeStrategyBrief:
    contract = {
        "preview_id": "preview-currency-001",
        "opportunity_id": "opportunity-currency-001",
        "viewer_promise": "Show why a higher salary abroad can leave less usable money.",
        "click_trigger": "A bigger salary can still produce a smaller life.",
        "payoff": "Reveal how rent, transfer fees, and exchange rates drain usable income.",
        "title_directions": (
            "Why Your Salary Abroad Still Feels Smaller",
            "The Hidden Cost of a Bigger Salary Abroad",
        ),
        "thumbnail_concepts": (
            {
                "overlay_text": "THE HIDDEN DRAIN",
                "visual_direction": "A payslip squeezed between rent and transfer fees.",
                "title_pairing": "The title names the contradiction; the image reveals the mechanism.",
            },
        ),
        "differentiation": "Use a worked usable-income breakdown for migrants.",
        "no_copying_required": True,
    }
    return EpisodeStrategyBrief(
        opportunity_id="opportunity-currency-001",
        topic="The hidden cost of a bigger salary abroad",
        viewer_promise=contract["viewer_promise"],
        click_trigger=contract["click_trigger"],
        payoff=contract["payoff"],
        title_directions=contract["title_directions"],
        thumbnail_concept=contract["thumbnail_concepts"][0]["visual_direction"],
        title_thumbnail_relationship=contract["thumbnail_concepts"][0]["title_pairing"],
        metadata={
            "channel_id": "currency-gap",
            "selected_preview_id": contract["preview_id"],
            "opportunity_preview_contract": contract,
        },
    )


def _context(tmp_path: Path) -> PipelineContext:
    root = tmp_path / "episode-001"
    root.mkdir()
    return PipelineContext(
        project_root=root,
        episode_id="episode-001",
        settings={
            "title": "Why Your Salary Abroad Still Feels Smaller",
            "publish": {
                "thumbnail": {
                    "prompt": "One clear salary-and-rent visual with bold mobile composition.",
                    "overlay_text": "WHERE DID IT GO?",
                }
            },
        },
    )
