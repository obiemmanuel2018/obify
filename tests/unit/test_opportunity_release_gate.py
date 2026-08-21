from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from obify.domain import (
    EpisodePlan,
    EpisodeStrategyBrief,
    ProductionBrief,
    PublishPackage,
    ResearchClaim,
    ResearchDossier,
    ResearchSource,
    ScenePlan,
    ThumbnailConcept,
)
from obify.domain.script import ScriptPlan, ScriptSegment
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.stages.plan.packaging.upload_package_stage import UploadPackageStage
from obify.pipeline.stages.review.review_stage import ReviewStage
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.plan.strategy.handoff import strategy_handoff_metadata
from obify.quality.approval import build_publish_readiness_report
from obify.quality.opportunity_release import (
    build_opportunity_release_report,
    opportunity_release_findings,
)


def test_aligned_selected_opportunity_is_release_ready() -> None:
    report = build_opportunity_release_report(_state())

    assert report["status"] == "ready"
    assert report["ready"] is True
    assert report["score"] == 1.0
    assert report["issues"] == ()
    assert set(report["identity"]["opportunity"].values()) == {
        "opportunity-currency-001"
    }


def test_changed_research_opportunity_id_blocks_release() -> None:
    state = _state()
    contract = dict(state.research.metadata["selected_opportunity_research_contract"])
    contract["opportunity_id"] = "different-opportunity"
    state = replace(
        state,
        research=replace(
            state.research,
            metadata={
                **state.research.metadata,
                "selected_opportunity_research_contract": contract,
            },
        ),
    )

    report = build_opportunity_release_report(state)

    assert report["status"] == "blocked"
    assert any(
        item["code"] == "opportunity_identity_continuity"
        for item in report["issues"]
    )
    assert any("opportunity ID changed" in item.message for item in opportunity_release_findings(report))


def test_missing_selected_evidence_in_script_blocks_release() -> None:
    state = replace(
        _state(),
        script=ScriptPlan(
            title="Why Your Salary Abroad Still Feels Smaller",
            segments=(
                ScriptSegment(
                    segment_id="segment-1",
                    scene_id="scene-1",
                    text="The episode introduces the question without the researched breakdown.",
                ),
            ),
        ),
    )

    report = build_opportunity_release_report(state)

    assert report["status"] == "blocked"
    assert report["components"]["requirement_coverage_status"] == "blocked"
    assert any(
        item["code"] == "research_to_script_coverage"
        for item in report["issues"]
    )


def test_title_drift_blocks_end_to_end_release() -> None:
    state = _state()
    state = state.with_publish_package(
        replace(state.publish_package, title="My Quiet Morning Routine")
    )

    report = build_opportunity_release_report(state)

    assert report["status"] == "blocked"
    assert report["components"]["packaging_promise_status"] == "blocked"
    assert any(
        item["code"] == "packaging_to_promise" for item in report["issues"]
    )


def test_qualified_unresolved_research_is_advisory_not_blocked() -> None:
    state = _state(requirement_status="unresolved")

    report = build_opportunity_release_report(state)

    assert report["status"] == "advisory"
    assert report["ready"] is True
    assert report["components"]["research_contract_status"] == "needs_resolution"
    assert report["components"]["requirement_coverage_status"] == "advisory"


def test_manual_episode_has_no_opportunity_release_requirement() -> None:
    state = PipelineState(
        script=ScriptPlan(title="Manual episode"),
        publish_package=PublishPackage(
            episode_id="episode-001",
            title="Manual episode",
        ),
    )

    report = build_opportunity_release_report(state)

    assert report["status"] == "not_applicable"
    assert report["ready"] is True
    assert report["required"] is False


def test_upload_stage_persists_release_gate(tmp_path: Path) -> None:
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
                narration="Rent and transfer fees reduce usable income.",
                metadata={
                    "claim_ids": ("claim-income",),
                    "source_ids": ("official",),
                },
            ),
        ),
    )

    result = UploadPackageStage().run(context, state)

    report = result.artifacts["opportunity_release_gate"]
    assert report["status"] == "ready"
    assert result.publish_package.metadata["opportunity_release_ready"] is True
    assert result.artifacts["upload_package"]["opportunity_release_status"] == "ready"
    assert context.cache.plan_artifact("opportunity-release-gate").exists()


def test_final_review_and_readiness_expose_blocked_release(tmp_path: Path) -> None:
    context = _context(tmp_path)
    state = _state()
    contract = dict(state.research.metadata["selected_opportunity_research_contract"])
    contract["preview_id"] = "different-preview"
    state = replace(
        state,
        research=replace(
            state.research,
            metadata={
                **state.research.metadata,
                "selected_opportunity_research_contract": contract,
            },
        ),
    )

    reviewed = ReviewStage().run(context, state)
    readiness = build_publish_readiness_report(context, reviewed)
    release_check = next(
        item for item in readiness["checks"] if item["id"] == "opportunity_release"
    )

    assert reviewed.review.metadata["opportunity_release_status"] == "blocked"
    assert any("preview ID changed" in item.message for item in reviewed.review.findings)
    assert release_check["required"] is True
    assert release_check["passed"] is False
    assert context.cache.review_artifact("opportunity-release-gate").exists()


def _state(*, requirement_status: str = "supported") -> PipelineState:
    strategy = _strategy()
    research_status = "ready" if requirement_status == "supported" else "needs_resolution"
    requirement = {
        "requirement_id": "req-001",
        "requirement": "A worked usable-income breakdown after rent and transfer fees",
        "status": requirement_status,
        "claim_ids": ("claim-income",),
        "source_ids": ("official",) if requirement_status == "supported" else (),
    }
    contract = {
        "opportunity_id": strategy.opportunity_id,
        "preview_id": strategy.metadata["selected_preview_id"],
        "evidence_map_id": "evidence-map-001",
        "status": research_status,
        "requirements": (requirement,),
    }
    if requirement_status == "supported":
        script_text = (
            "The official breakdown shows how rent and transfer fees reduce usable income "
            "even when the headline salary is higher."
        )
    else:
        script_text = (
            "Evidence is limited, so we cannot confirm the exact usable-income breakdown "
            "after rent and transfer fees."
        )
    package = PublishPackage(
        episode_id="episode-001",
        title="Why Your Salary Abroad Still Feels Smaller",
        thumbnail_concepts=(
            ThumbnailConcept(
                concept_id="thumb-1",
                overlay_text="THE HIDDEN DRAIN",
                visual_direction="A payslip squeezed between rent and transfer fees.",
                rationale="Shows the mechanism behind the salary contradiction.",
            ),
        ),
        metadata=strategy_handoff_metadata(strategy),
    )
    return PipelineState(
        production_brief=ProductionBrief(
            title=package.title,
            premise="Explain why higher salary can produce less usable income.",
            research_need="standard",
            metadata=strategy_handoff_metadata(strategy),
        ),
        research=ResearchDossier(
            topic="Usable income abroad",
            sources=(
                ResearchSource(
                    source_id="official",
                    title="Official household cost report",
                    url="https://statistics.example/household-costs",
                    source_type="official",
                ),
            ),
            claims=(
                ResearchClaim(
                    claim_id="claim-context",
                    text="The official report documents household costs.",
                    source_ids=("official",),
                    status="verified",
                ),
                ResearchClaim(
                    claim_id="claim-income",
                    text="Rent and transfer fees reduce usable income.",
                    source_ids=("official",),
                    status=("verified" if requirement_status == "supported" else "uncertain"),
                ),
            ),
            metadata={
                "status": "ready",
                "selected_opportunity_research_contract": contract,
            },
        ),
        script=ScriptPlan(
            title=package.title,
            synopsis="A higher salary can still leave less usable income.",
            segments=(
                ScriptSegment(
                    segment_id="segment-1",
                    scene_id="scene-1",
                    text=script_text,
                    metadata={
                        "claim_ids": ("claim-income",),
                        "source_ids": ("official",),
                    },
                ),
            ),
        ),
        publish_package=package,
        artifacts={
            "episode_strategy_brief": strategy,
            "plan_quality": {"status": "approved"},
        },
    )


def _strategy() -> EpisodeStrategyBrief:
    contract = {
        "preview_id": "preview-currency-001",
        "opportunity_id": "opportunity-currency-001",
        "evidence_map_id": "evidence-map-001",
        "viewer_promise": "Show why a higher salary abroad can leave less usable money.",
        "click_trigger": "A bigger salary can still produce a smaller life.",
        "payoff": "Reveal how rent and transfer fees drain usable income.",
        "title_directions": ("Why Your Salary Abroad Still Feels Smaller",),
        "thumbnail_concepts": (
            {
                "overlay_text": "THE HIDDEN DRAIN",
                "visual_direction": "A payslip squeezed between rent and transfer fees.",
                "title_pairing": "The title names the contradiction; the image reveals the mechanism.",
            },
        ),
        "evidence_requirements": (
            "A worked usable-income breakdown after rent and transfer fees",
        ),
        "differentiation": "Use a worked usable-income breakdown for migrants.",
        "no_copying_required": True,
    }
    return EpisodeStrategyBrief(
        opportunity_id=contract["opportunity_id"],
        topic="The hidden cost of a bigger salary abroad",
        viewer_promise=contract["viewer_promise"],
        click_trigger=contract["click_trigger"],
        payoff=contract["payoff"],
        title_directions=contract["title_directions"],
        thumbnail_concept=contract["thumbnail_concepts"][0]["visual_direction"],
        title_thumbnail_relationship=contract["thumbnail_concepts"][0]["title_pairing"],
        must_cover_evidence=contract["evidence_requirements"],
        metadata={
            "channel_id": "currency-gap",
            "selected_preview_id": contract["preview_id"],
            "opportunity_preview_contract": contract,
        },
    )


def _context(tmp_path: Path) -> PipelineContext:
    root = tmp_path / "episode-001"
    root.mkdir()
    return PipelineContext(project_root=root, episode_id="episode-001")
