from __future__ import annotations

import json
from pathlib import Path

import pytest

from obify.agents import AgentInput, AgentRegistry, AgentResult
from obify.domain import Clip, ClipPlan, EpisodePlan, ScenePlan, TimingPlan
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState
from obify.pipeline.stages.prepare.visual_stage import VisualStage, VisualStageError


class _InvalidVisualDirector:
    name = "invalid_visual_director"
    role = "visual_director"

    def __init__(self) -> None:
        self.calls = 0

    def run(self, inputs: AgentInput) -> AgentResult:
        self.calls += 1
        return AgentResult(
            intent={"prompt": "Invalid scene response without clip_directions."},
            confidence=0.2,
        )


def test_visual_director_stops_and_records_failure_when_first_batch_fails(
    tmp_path: Path,
) -> None:
    agent = _InvalidVisualDirector()
    context = PipelineContext(
        project_root=tmp_path / "episode-001",
        episode_id="ep-001",
        settings={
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

    with pytest.raises(VisualStageError, match="Failure record:"):
        VisualStage(agents=AgentRegistry(agents={}).with_agent(agent)).run(context, state)

    assert agent.calls == 1
    failures = tuple((context.project.plans_dir / "visual-director-failures").glob("*.json"))
    assert len(failures) == 1
    record = json.loads(failures[0].read_text(encoding="utf-8"))
    assert record["kind"] == "obify.v2.visual_director_scene_failure"
    assert record["scene_id"] == "scene-001"
    assert record["clip_ids"] == ["visual-001"]
    assert record["diagnostic"]["reason"] == "visual_director visible_character_ids is required."
    assert not (context.project.plans_dir / "visual-director-scenes").exists()
