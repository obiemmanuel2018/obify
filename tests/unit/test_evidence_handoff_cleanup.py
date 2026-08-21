from __future__ import annotations

from pathlib import Path

from obify.agents import AgentInput, AgentRegistry, AgentResult
from obify.domain import (
    EditorialBeat,
    EditorialPlan,
    EpisodePlan,
    ProductionBrief,
    ResearchClaim,
    ResearchDossier,
    ResearchSource,
    RetentionPlan,
)
from obify.domain.script import ScriptPlan, ScriptSegment
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.stages.plan.validation.plan_quality_stage import _source_grounding_findings
from obify.pipeline.stages.plan.story.script_quality_stage import ScriptQualityStage
from obify.pipeline.contracts.state import PipelineState
from obify.quality.source_grounding import (
    build_source_grounding_report,
    source_grounding_findings,
)


def test_script_quality_rewrite_records_fresh_research_handoff(tmp_path: Path) -> None:
    class _RewriteSceneWriter:
        name = "rewrite-scene-writer"
        role = "scene_writer"

        def run(self, inputs: AgentInput) -> AgentResult:
            assert inputs.context["research_packet"]["metadata"]["selected_claim_ids"] == (
                "claim-001",
            )
            return AgentResult(
                intent={
                    "title": "The Hidden Cost",
                    "segments": (
                        {
                            "segment_id": "seg-001",
                            "scene_id": "scene-001",
                            "text": "A single tap starts a cost chain you never see until the bill arrives.",
                            "visual_anchor": "A finger taps buy-now on a phone screen",
                            "estimated_duration_sec": 12.0,
                            "claim_ids": ("claim-001",),
                            "source_ids": ("src-001",),
                        },
                        {
                            "segment_id": "seg-002",
                            "scene_id": "scene-002",
                            "text": "The documented fee appears only after the checkout has already felt effortless.",
                            "visual_anchor": "A statement reveals a highlighted service fee",
                            "estimated_duration_sec": 14.0,
                            "claim_ids": ("claim-001",),
                            "source_ids": ("src-001",),
                        },
                        {
                            "segment_id": "seg-003",
                            "scene_id": "scene-003",
                            "text": "Convenience hides the cost until the repeated charge feels normal.",
                            "visual_anchor": "Repeated charges stack across a monthly calendar",
                            "estimated_duration_sec": 12.0,
                            "claim_ids": ("claim-001",),
                            "source_ids": ("src-001",),
                        },
                    ),
                },
                confidence=0.9,
            )

    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="episode-001",
    )
    state = PipelineState(
        episode=EpisodePlan(
            episode_id="episode-001",
            title="The Hidden Cost",
            target_duration_sec=40.0,
        ),
        retention=RetentionPlan(
            core_question="What does convenience quietly cost you?",
            opening_hook="A single tap starts a cost chain you never see.",
            viewer_implication="The viewer may be paying without noticing.",
            reveal_ladder=("tap", "fee", "habit"),
            closing_payoff="Convenience hides the cost until the repeated charge feels normal.",
        ),
        research=ResearchDossier(
            topic="Checkout fees",
            sources=(ResearchSource(source_id="src-001", title="Fee report"),),
            claims=(
                ResearchClaim(
                    claim_id="claim-001",
                    text="A documented service fee can appear after checkout.",
                    source_ids=("src-001",),
                ),
            ),
            metadata={"status": "ready"},
        ),
        script=ScriptPlan(
            title="The Hidden Cost",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text="In this video, we explore the hidden cost of convenience.",
                    metadata={"visual_anchor": "Phone checkout"},
                ),
            ),
            metadata={
                "source": "scene_writer_agent",
                "promise_alignment": {"viewer_promise": "Reveal the hidden fee."},
                "research_handoff": {
                    "selected_claim_ids": ("stale-claim",),
                    "selected_source_ids": ("stale-source",),
                },
            },
        ),
    )

    result = ScriptQualityStage(
        agents=AgentRegistry(agents={"scene_writer": _RewriteSceneWriter()})
    ).run(context, state)

    script = result.require_script()
    handoff = script.metadata["research_handoff"]
    assert result.artifacts["script_quality"]["rewrite"]["accepted"] is True
    assert handoff["packet_role"] == "scene_writer"
    assert handoff["packet_status"] == "ready"
    assert handoff["selected_claim_ids"] == ("claim-001",)
    assert handoff["selected_source_ids"] == ("src-001",)
    assert script.metadata["promise_alignment"]["viewer_promise"] == "Reveal the hidden fee."
    assert script.metadata["agent_source"] == "scene_writer_script_quality_rewrite"


def test_internal_alignment_advisory_stays_auditable_but_not_creator_facing() -> None:
    state = PipelineState(
        production_brief=ProductionBrief(
            title="Informal transfers",
            premise="Explain a documented transfer system.",
            research_need="standard",
        ),
        research=ResearchDossier(
            topic="Informal transfers",
            sources=(ResearchSource(source_id="src-001", title="Regulatory guide"),),
            claims=(
                ResearchClaim(
                    claim_id="claim-001",
                    text="A registered transfer operator must follow the regulator's licensing rules.",
                    source_ids=("src-001",),
                ),
            ),
            metadata={"status": "ready"},
        ),
        editorial=EditorialPlan(
            title="Informal transfers",
            premise="Explain a documented transfer system.",
            beats=(
                EditorialBeat(
                    beat_id="beat-001",
                    summary="A family writes a name and amount into a paper ledger.",
                    metadata={
                        "claim_ids": ("claim-001",),
                        "source_ids": ("src-001",),
                        "source_alignment": {"status": "partially_aligned"},
                    },
                ),
            ),
        ),
        script=ScriptPlan(
            title="Informal transfers",
            segments=(
                ScriptSegment(
                    segment_id="seg-001",
                    scene_id="scene-001",
                    text="A registered transfer operator must follow the regulator's licensing rules.",
                    metadata={
                        "claim_ids": ("claim-001",),
                        "source_ids": ("src-001",),
                    },
                ),
            ),
        ),
    )

    report = build_source_grounding_report(state)
    internal = tuple(
        issue for issue in report["issues"] if issue.get("code") == "weak_claim_alignment"
    )

    assert internal
    assert all(issue["creator_action_required"] is False for issue in internal)
    assert report["internal_advisory_issue_count"] == len(internal)
    assert report["creator_action_issue_count"] == 0
    assert source_grounding_findings(report) == ()

    plan_findings: list[dict] = []
    _source_grounding_findings(plan_findings, report)
    assert plan_findings == []

    blocking_report = {
        "required": True,
        "issues": (
            *internal,
            {
                "severity": "error",
                "code": "unknown_claim_ids",
                "message": "A script item references an unknown claim.",
                "creator_action_required": True,
            },
        ),
    }
    _source_grounding_findings(plan_findings, blocking_report)
    assert len(plan_findings) == 1
    assert plan_findings[0]["severity"] == "error"
