from __future__ import annotations

from pathlib import Path

import pytest

from obify.domain import EpisodePlan, PublishPackage, ScenePlan, ThumbnailConcept
from obify.domain.script import ScriptPlan, ScriptSegment
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.production.presets import build_production_stages
from obify.pipeline.contracts.state import PipelineState
from obify.quality.production_gate import (
    GATE_ARTIFACT,
    ProductionGateError,
    require_production_gate,
    write_production_gate,
)


def test_default_graph_has_eleven_milestones_without_approval() -> None:
    assert tuple(stage.name for stage in build_production_stages()) == (
        "plan_foundation",
        "story",
        "plan_validation",
        "voiceover",
        "timing",
        "visual",
        "character_continuity",
        "assets",
        "render",
        "finalize",
        "review",
    )


def test_ready_gate_continues_with_advisory_cost_forecast(tmp_path: Path) -> None:
    context = _context(tmp_path)
    state = write_production_gate(context, _ready_state())

    assert state.artifacts[GATE_ARTIFACT]["ready"] is True
    assert require_production_gate(context, state) is state


def test_missing_script_blocks_automatic_production(tmp_path: Path) -> None:
    context = _context(tmp_path)
    state = write_production_gate(context, PipelineState())

    with pytest.raises(ProductionGateError, match="script_present"):
        require_production_gate(context, state)


def _context(tmp_path: Path) -> PipelineContext:
    root = tmp_path / "episode-001"
    root.mkdir()
    return PipelineContext(
        project_root=root,
        episode_id="episode-001",
        settings={
            "generation": {
                "voice": {"enabled": True, "provider": "elevenlabs"},
                "image": {"enabled": True, "provider": "fal"},
            },
        },
    )


def _ready_state() -> PipelineState:
    return PipelineState(
        episode=EpisodePlan(
            episode_id="episode-001",
            title="Automatic Production",
            target_duration_sec=60.0,
        ),
        script=ScriptPlan(
            title="Automatic Production",
            synopsis="A deterministic automation fixture.",
            segments=(
                ScriptSegment(
                    segment_id="segment-001",
                    scene_id="scene-001",
                    text="A complete plan proceeds automatically when every gate passes.",
                    estimated_duration_sec=12.0,
                ),
            ),
        ),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="Automatic gate",
                narration="A complete plan proceeds automatically.",
            ),
        ),
        publish_package=PublishPackage(
            episode_id="episode-001",
            title="Automatic Production",
            description="A complete package.",
            thumbnail_concepts=(
                ThumbnailConcept(
                    concept_id="thumb-001",
                    overlay_text="AUTO",
                    visual_direction="A green production status light.",
                    rationale="Makes automation visible.",
                ),
            ),
        ),
        artifacts={
            "plan_quality": {"status": "approved", "findings": ()},
            "plan_cost": {
                "known_cost_usd": 0.0,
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