from __future__ import annotations

from pathlib import Path

import pytest

from obify.agents import AgentInput, AgentRegistry, AgentResult
from obify.domain import Clip, ClipPlan, EpisodePlan, ScenePlan, TimingPlan
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.prepare.visuals.stage import VisualStage, VisualStageError


class _InvalidVisualDirector:
    name = "invalid_visual_director"
    role = "visual_director"

    def __init__(self) -> None:
        self.calls = 0

    def run(self, inputs: AgentInput) -> AgentResult:
        self.calls += 1
        return AgentResult(
            intent={},
            confidence=0.2,
        )


def test_visual_director_blocks_invalid_clip_fallback(
    tmp_path: Path,
) -> None:
    agent = _InvalidVisualDirector()
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
            "visual_flow": False,
            "agents": {
                "fallback_policy": "block",
                "visual_director": {"max_parallel_scene_batches": 4},
            }
        },
    )
    scenes = (
        ScenePlan(scene_id="scene-001", title="First", narration="First scene."),
        ScenePlan(scene_id="scene-002", title="Second", narration="Second scene."),
    )
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="Fail fast"),
        scenes=scenes,
        timing=TimingPlan(duration_sec=8.0),
        clips=ClipPlan(
            clips=(
                Clip(
                    clip_id="visual-001",
                    scene_id="scene-001",
                    start_sec=0.0,
                    end_sec=4.0,
                    narration="First scene.",
                    visual_brief="First visual.",
                ),
                Clip(
                    clip_id="visual-002",
                    scene_id="scene-002",
                    start_sec=4.0,
                    end_sec=8.0,
                    narration="Second scene.",
                    visual_brief="Second visual.",
                ),
            )
        ),
    )

    with pytest.raises(VisualStageError, match="fallback is blocked"):
        VisualStage(agents=AgentRegistry(agents={}).with_agent(agent)).run(context, state)

    assert agent.calls == 1
