from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from click.testing import CliRunner

from obify.app.cli import commands as commands_module
from obify.app.cli.commands import v2_group
from obify.domain import (
    EpisodePlan,
    PublishPackage,
    ScenePlan,
    ThumbnailConcept,
)
from obify.domain.script import ScriptPlan, ScriptSegment
from obify.pipeline.context import PipelineContext
from obify.pipeline.persistence import PipelineStatePersistence, load_state_from_plans
from obify.pipeline.presets import build_production_stages
from obify.pipeline.resume import plan_resume_dry_run
from obify.pipeline.stages.plan.preproduction_stage import PreProductionApprovalStage
from obify.pipeline.state import PipelineState
from obify.quality.preproduction import (
    CHECKPOINT_ARTIFACT,
    DECISION_ARTIFACT,
    PreProductionApprovalError,
    apply_preproduction_decision,
    build_preproduction_checkpoint,
)


def test_selected_preproduction_checkpoint_requires_explicit_approval(
    tmp_path: Path,
) -> None:
    context = _context(tmp_path)
    state = _ready_state()

    checkpoint = build_preproduction_checkpoint(context, state)

    assert checkpoint["ready"] is True
    assert checkpoint["approval_required"] is True
    assert checkpoint["approval_status"] == "awaiting_approval"
    assert checkpoint["cost"]["known_planning_cost_usd"] == 0.42
    assert checkpoint["cost"]["estimated_remaining_cost_usd"] == 1.25
    assert checkpoint["packaging"]["thumbnail_concepts"][0]["overlay_text"] == "NO BANK?"
    with pytest.raises(PreProductionApprovalError, match="has not been recorded"):
        PreProductionApprovalStage().run(context, state)


def test_approval_is_bound_to_checkpoint_fingerprint_and_becomes_stale(
    tmp_path: Path,
) -> None:
    context = _context(tmp_path)
    state = _ready_state()
    state = apply_preproduction_decision(
        context,
        state,
        decision="approved",
        note="The script, evidence, and package are ready.",
    )

    approved = PreProductionApprovalStage().run(context, state)
    assert approved.artifacts[CHECKPOINT_ARTIFACT]["approval_status"] == "approved"

    script = state.require_script()
    changed = state.with_script(
        replace(
            script,
            segments=(
                replace(
                    script.segments[0],
                    text="A changed opening creates a different production promise.",
                ),
            ),
        )
    )
    stale = build_preproduction_checkpoint(context, changed)

    assert stale["approval_status"] == "stale"
    with pytest.raises(PreProductionApprovalError, match="approval is stale"):
        PreProductionApprovalStage().run(context, changed)


def test_revision_request_prevents_production(tmp_path: Path) -> None:
    context = _context(tmp_path)
    state = apply_preproduction_decision(
        context,
        _ready_state(),
        decision="revision_requested",
        note="The opening needs a clearer mechanism demonstration.",
    )

    checkpoint = state.artifacts[CHECKPOINT_ARTIFACT]
    assert checkpoint["approval_status"] == "revision_requested"
    with pytest.raises(PreProductionApprovalError, match="requested revisions"):
        PreProductionApprovalStage().run(context, state)


def test_preproduction_stages_precede_voice_direction_and_resume_waits() -> None:
    names = tuple(stage.name for stage in build_production_stages())
    checkpoint_index = names.index("preproduction_checkpoint")
    approval_index = names.index("preproduction_approval")
    voice_index = names.index("voiceover_direction")
    assert checkpoint_index < approval_index < voice_index

    state = _ready_state().with_artifact(
        CHECKPOINT_ARTIFACT,
        {
            "approval_required": True,
            "fingerprint": "current-plan",
        },
    )
    order = (
        "preproduction_checkpoint",
        "preproduction_approval",
        "voiceover_direction",
    )
    assert plan_resume_dry_run(state, stage_order=order).next_stage == "preproduction_approval"

    state = state.with_artifact(
        DECISION_ARTIFACT,
        {
            "decision": "approved",
            "approved": True,
            "checkpoint_fingerprint": "current-plan",
        },
    )
    assert plan_resume_dry_run(state, stage_order=order).next_stage == "voiceover_direction"


def test_prepare_command_records_implicit_preproduction_approval(
    tmp_path: Path,
) -> None:
    context = _context(tmp_path)
    state = _ready_state()
    PipelineStatePersistence().persist(
        context,
        state,
        stage_name="preproduction_checkpoint",
        prune_missing_plans=False,
    )

    updated = commands_module._approve_preproduction_when_preparing(context, state)

    decision = updated.artifacts[DECISION_ARTIFACT]
    assert decision["approved"] is True
    assert decision["decision"] == "approved"
    assert decision["note"] == "Creator proceeded to prepare; approved for production."
    assert updated.artifacts[CHECKPOINT_ARTIFACT]["approval_status"] == "approved"
    reloaded = load_state_from_plans(context)
    assert reloaded.artifacts[DECISION_ARTIFACT]["approved"] is True


def test_preproduction_cli_summarizes_and_approves_persisted_plan(
    tmp_path: Path,
) -> None:
    context = _context(tmp_path)
    state = _ready_state()
    PipelineStatePersistence().persist(
        context,
        state,
        stage_name="preproduction_checkpoint",
        prune_missing_plans=False,
    )
    (context.project.root / "obify.yaml").write_text(
        "quality:\n  preproduction:\n    required: true\n    estimated_remaining_cost_usd: 1.25\n",
        encoding="utf-8",
    )
    runner = CliRunner()

    summary = runner.invoke(
        v2_group,
        ["preproduction", "summary", str(context.project.root)],
    )
    assert summary.exit_code == 0, summary.output
    assert "pre-production approval: required=true status=awaiting_approval" in summary.output
    assert "package title: The Money Network Banks Don't Control" in summary.output

    approved = runner.invoke(
        v2_group,
        [
            "preproduction",
            "approve",
            str(context.project.root),
            "--note",
            "Approved after reviewing the complete plan.",
        ],
    )
    assert approved.exit_code == 0, approved.output
    assert "pre-production approved" in approved.output
    reloaded = load_state_from_plans(context)
    assert reloaded.artifacts[DECISION_ARTIFACT]["approved"] is True
    assert reloaded.artifacts[CHECKPOINT_ARTIFACT]["approval_status"] == "approved"


def _context(tmp_path: Path) -> PipelineContext:
    root = tmp_path / "episode-001"
    root.mkdir()
    return PipelineContext(
        project_root=root,
        episode_id="episode-001",
        settings={
            "quality": {
                "preproduction": {
                    "required": True,
                    "estimated_remaining_cost_usd": 1.25,
                }
            }
        },
    )


def _ready_state() -> PipelineState:
    return PipelineState(
        episode=EpisodePlan(
            episode_id="episode-001",
            title="How Families Move Money Without a Bank",
            target_duration_sec=60.0,
        ),
        script=ScriptPlan(
            title="How Families Move Money Without a Bank",
            synopsis="Explain how a trust ledger can move value.",
            segments=(
                ScriptSegment(
                    segment_id="segment-001",
                    scene_id="scene-001",
                    text="A family can move value before a conventional bank screen appears.",
                    estimated_duration_sec=12.0,
                ),
            ),
            metadata={"source": "scene_writer_agent"},
        ),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="The trust ledger",
                narration="A family can move value before a conventional bank screen appears.",
            ),
        ),
        publish_package=PublishPackage(
            episode_id="episode-001",
            title="The Money Network Banks Don't Control",
            description="See how a trust ledger can move value without a conventional bank transfer.",
            thumbnail_concepts=(
                ThumbnailConcept(
                    concept_id="thumb-001",
                    overlay_text="NO BANK?",
                    visual_direction="A hand passes a paper ledger across a table.",
                    rationale="Turns the mechanism into one visual question.",
                ),
            ),
        ),
        artifacts={
            "plan_quality": {"status": "approved", "findings": ()},
            "plan_cost": {
                "known_cost_usd": 0.42,
                "coverage": "known",
                "unknown_cost_item_count": 0,
            },
            "evidence_binder": {
                "status": "ready",
                "ready": True,
                "required": False,
                "bound_segment_count": 0,
                "unbound_factual_count": 0,
            },
        },
    )
