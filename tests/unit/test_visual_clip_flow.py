from __future__ import annotations

from pathlib import Path

import pytest

from obify.agents import AgentInput, AgentRegistry, AgentResult
from obify.domain import Clip, ClipPlan, EpisodePlan, ScenePlan, TimingPlan
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.prepare.visuals.stage import VisualStage, VisualStageError


class _ClipAgent:
    name = "clip-agent"
    role = "visual_director"

    def __init__(self) -> None:
        self.inputs: list[AgentInput] = []

    def run(self, inputs: AgentInput) -> AgentResult:
        self.inputs.append(inputs)
        return AgentResult(intent={"prompt": f"strong prompt for {inputs.context['clip_id']}"})


def _context(tmp_path: Path) -> PipelineContext:
    return PipelineContext(project_root=tmp_path, episode_id="ep-001", settings={"agents": {"fallback_policy": "warn"}})

def _state(clips: tuple[Clip, ...] | None) -> PipelineState:
    return PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="Episode"),
        scenes=(ScenePlan(scene_id="scene-001", title="Scene", narration="Narration"),),
        timing=TimingPlan(duration_sec=8.0),
        clips=ClipPlan(clips=clips) if clips is not None else None,
    )

def test_visual_stage_requires_timed_clips(tmp_path: Path) -> None:
    with pytest.raises(VisualStageError, match="requires timed clips"):
        VisualStage().run(_context(tmp_path), _state(None))

def test_visual_director_runs_once_per_clip(tmp_path: Path) -> None:
    agent = _ClipAgent()
    clips = (
        Clip(clip_id="clip-001", scene_id="scene-001", start_sec=0, end_sec=4, visual_brief="First"),
        Clip(clip_id="clip-002", scene_id="scene-001", start_sec=4, end_sec=8, visual_brief="Second"),
    )
    result = VisualStage(agents=AgentRegistry(agents={}).with_agent(agent)).run(
        _context(tmp_path), _state(clips)
    )
    assert [item.context["clip_id"] for item in agent.inputs] == ["clip-001", "clip-002"]
    assert [request.beat_id for request in result.assets.requests] == ["clip-001", "clip-002"]  # type: ignore[union-attr]
    assert [shot.clip_id for shot in result.visual_plan.shots] == ["clip-001", "clip-002"]  # type: ignore[union-attr]
