from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from obify.agents import AgentInput, AgentRegistry, AgentResult
from obify.domain import (
    EpisodePlan,
    EpisodeStrategyBrief,
    ProductionBrief,
    PublishPackage,
    ResearchClaim,
    ResearchDossier,
    ResearchSource,
    RetentionPlan,
    ScenePlan,
    ThumbnailConcept,
)
from obify.domain.script import ScriptPlan, ScriptSegment
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.runtime.persistence import PipelineStatePersistence, load_state_from_plans
from obify.pipeline.stages.plan.packaging.upload_package_stage import UploadPackageStage
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.plan.strategy.handoff import strategy_handoff_metadata
from obify.quality.opportunity_release import build_opportunity_release_report
from obify.quality.publisher import _supplemental_thumbnail_concepts
from obify.quality.packaging_promise import build_packaging_to_promise_report
from obify.quality.requirement_coverage import (
    build_research_to_script_requirement_report,
)
from obify.research.requirements import build_selected_opportunity_research_contract


def test_evidence_directive_binds_operational_claim_and_conditional_policy_can_skip() -> None:
    brief = _brief(
        requirements=(
            "Use attributable sources for how specific systems operate; do not rely on YouTube descriptions as proof.",
            "Confirm fee, exchange-rate, settlement, and consumer-protection claims with primary or expert sources.",
        )
    )
    dossier = ResearchDossier(
        topic=brief.title,
        sources=(
            ResearchSource(
                source_id="academic-hawala",
                title="Documented informal transfer operations",
                url="https://research.example/hawala-operations",
                source_type="academic",
            ),
        ),
        claims=(
            ResearchClaim(
                claim_id="claim-operation",
                text=(
                    "A sender gives cash to a hawaladar, who contacts a counterpart "
                    "responsible for paying the recipient."
                ),
                source_ids=("academic-hawala",),
            ),
        ),
    )

    contract = build_selected_opportunity_research_contract(brief, dossier)

    assert contract is not None
    assert contract.status == "ready"
    assert contract.schema_version == 2
    assert contract.requirements[0].status == "supported"
    assert contract.requirements[0].requirement_type == "evidence_directive"
    assert contract.requirements[0].claim_ids == ("claim-operation",)
    assert contract.requirements[1].status == "not_applicable"
    assert contract.requirements[1].requirement_type == "conditional_evidence"
    assert contract.metadata["not_applicable_count"] == 1


def test_not_applicable_requirement_does_not_create_script_warning() -> None:
    state = PipelineState(
        research=ResearchDossier(
            topic="Informal transfer systems",
            metadata={
                "selected_opportunity_research_contract": {
                    "opportunity_id": "opportunity-1",
                    "preview_id": "preview-1",
                    "status": "ready",
                    "requirements": (
                        {
                            "requirement_id": "req-001",
                            "requirement": "Confirm fee claims with primary sources.",
                            "status": "not_applicable",
                            "claim_ids": (),
                            "source_ids": (),
                        },
                    ),
                }
            },
        ),
        script=ScriptPlan(
            title="How families move money without a bank",
            segments=(
                ScriptSegment(
                    segment_id="segment-1",
                    scene_id="scene-1",
                    text="Before trusting any system, ask what fees may apply.",
                ),
            ),
        ),
    )

    report = build_research_to_script_requirement_report(state)

    assert report["status"] == "ready"
    assert report["not_applicable_requirement_count"] == 1
    assert report["coverage"][0]["script_status"] == "not_applicable"
    assert report["issues"] == ()


def test_failed_publisher_repair_blocks_packaging_release() -> None:
    state = _release_state()
    package = state.publish_package
    assert package is not None
    state = state.with_publish_package(
        PublishPackage(
            **{
                **package.__dict__,
                "metadata": {
                    **package.metadata,
                    "publisher_used": True,
                    "publisher_status": "applied",
                    "publisher_repair_status": "not_repaired",
                    "publisher_copy_quality_findings": (
                        {"code": "too_few_thumbnail_concepts"},
                    ),
                },
            }
        )
    )

    report = build_packaging_to_promise_report(state)

    assert report["status"] == "blocked"
    assert any(item["code"] == "publisher_output_usable" for item in report["issues"])


def test_failed_metadata_publisher_uses_deterministic_fallback_without_repair(
    tmp_path: Path,
) -> None:
    root = tmp_path / "episode-001"
    root.mkdir()
    context = PipelineContext(
        project_root=root,
        episode_id="episode-001",
        settings={
            "title": "How Families Move Money Without a Bank",
            "publish": {
                "thumbnail": {
                    "prompt": "A family passes a handwritten ledger across a table.",
                    "overlay_text": "NO BANK",
                }
            },
        },
    )
    state = replace(
        _release_state(),
        episode=EpisodePlan(
            episode_id="episode-001",
            title="How Families Move Money Without a Bank",
        ),
        retention=RetentionPlan(
            core_question="Why can money move without a conventional bank transfer?",
            opening_hook="A family needs to move money before any bank screen appears.",
            viewer_implication=(
                "If your life crosses borders, you may encounter a trust-based "
                "money system before you understand its rules."
            ),
        ),
        scenes=(
            ScenePlan(
                scene_id="scene-1",
                title="The trust ledger",
                narration="A counterpart records the obligation and pays the recipient.",
            ),
        ),
        publish_package=None,
    )
    calls: list[AgentInput] = []

    class _WeakPublisher:
        name = "weak-publisher"
        role = "publisher"

        def run(self, inputs: AgentInput) -> AgentResult:
            calls.append(inputs)
            return AgentResult(confidence=0.4).with_intent(
                title="How Families Move Money Without a Bank",
                description="A documentary about informal transfers.",
                thumbnail_concepts=(
                    {
                        "overlay_text": "THE TRUTH",
                        "visual_direction": "A generic bank image.",
                    },
                ),
            )

    result = UploadPackageStage(
        agents=AgentRegistry(agents={}).with_agent(_WeakPublisher())
    ).run(context, state)

    assert len(calls) == 1
    assert result.publish_package is not None
    package = result.publish_package
    assert package.metadata["publisher_status"] == "deterministic_fallback"
    assert package.metadata["publisher_final_quality_status"] == "fallback"
    assert package.metadata["publisher_final_quality_ready"] is True
    assert [item.overlay_text for item in package.thumbnail_concepts] == ["NO BANK"]
    assert package.description.startswith("A family needs to move money")
    assert result.artifacts["packaging_to_promise_validation"]["status"] == "advisory"
    assert result.artifacts["opportunity_release_gate"]["status"] == "ready"


def test_publisher_supplement_preserves_selected_thumbnail_strategy() -> None:
    concepts = _supplemental_thumbnail_concepts(
        _release_state(),
        title="How Families Move Money Without a Bank",
    )

    assert len(concepts) == 3
    assert concepts[0].overlay_text == "NO BANK"
    assert concepts[0].visual_direction == "A hand passes a ledger across a table."
    assert all(
        "?" in item.overlay_text or item.overlay_text == "NO BANK"
        for item in concepts
    )


def test_persisted_artifacts_keep_release_score_stable_after_reload(tmp_path: Path) -> None:
    root = tmp_path / "episode-001"
    root.mkdir()
    context = PipelineContext(project_root=root, episode_id="episode-001")
    state = _release_state()
    before = build_opportunity_release_report(state)

    PipelineStatePersistence().persist(context, state, stage_name="upload_package")
    loaded = load_state_from_plans(context)
    after = build_opportunity_release_report(loaded)

    assert isinstance(loaded.artifacts["episode_strategy_brief"], EpisodeStrategyBrief)
    assert loaded.artifacts["plan_quality"] == {"status": "approved"}
    assert context.cache.plan_artifact("pipeline-artifacts").exists()
    assert after["status"] == before["status"]
    assert after["score"] == before["score"]
    assert after["components"] == before["components"]


def _brief(*, requirements: tuple[str, ...]) -> ProductionBrief:
    return ProductionBrief(
        title="How families move money without a bank",
        premise="Explain a documented trust-based transfer mechanism.",
        research_need="none",
        metadata={
            "opportunity_preview_contract": {
                "preview_id": "preview-1",
                "opportunity_id": "opportunity-1",
                "evidence_map_id": "evidence-map-1",
                "evidence_requirements": requirements,
            }
        },
    )


def _release_state() -> PipelineState:
    contract = {
        "preview_id": "preview-1",
        "opportunity_id": "opportunity-1",
        "viewer_promise": "Show how a documented trust-based transfer works.",
        "click_trigger": "Money can move through a trusted ledger instead of a bank.",
        "payoff": "Explain the trusted ledger and the recipient payout.",
        "title_directions": ("How Families Move Money Without a Bank",),
        "thumbnail_concepts": (
            {
                "overlay_text": "NO BANK",
                "visual_direction": "A hand passes a ledger across a table.",
            },
        ),
        "differentiation": "Explain the mechanism without copying public packaging.",
        "no_copying_required": True,
    }
    strategy = EpisodeStrategyBrief(
        opportunity_id="opportunity-1",
        topic="Trust-based transfers",
        viewer_promise=contract["viewer_promise"],
        click_trigger=contract["click_trigger"],
        payoff=contract["payoff"],
        title_directions=contract["title_directions"],
        thumbnail_concept=contract["thumbnail_concepts"][0]["visual_direction"],
        metadata={
            "selected_preview_id": "preview-1",
            "opportunity_preview_contract": contract,
        },
    )
    package = PublishPackage(
        episode_id="episode-001",
        title="How Families Move Money Without a Bank",
        thumbnail_concepts=(
            ThumbnailConcept(
                concept_id="thumb-1",
                overlay_text="NO BANK",
                visual_direction="A hand passes a ledger across a table.",
            ),
        ),
        metadata=strategy_handoff_metadata(strategy),
    )
    return PipelineState(
        production_brief=_brief(requirements=()),
        script=ScriptPlan(
            title=package.title,
            segments=(
                ScriptSegment(
                    segment_id="segment-1",
                    scene_id="scene-1",
                    text=(
                        "A trusted ledger records the obligation, then a counterpart "
                        "pays the recipient without a conventional bank transfer."
                    ),
                ),
            ),
        ),
        publish_package=package,
        artifacts={
            "episode_strategy_brief": strategy,
            "plan_quality": {"status": "approved"},
        },
    )
