from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from obify.agents import AgentRegistry, AgentResult
from obify.domain import Clip, ClipPlan, EpisodePlan, ScenePlan, TimingPlan
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.prepare.visuals.stage import VisualStage, VisualStageError
from obify.pipeline.stages.prepare.visuals.storyboard import (
    build_storyboard,
    repair_storyboard,
    retime_clips_for_storyboard,
    validate_storyboard,
)
from obify.quality.visual_storyboard import visual_storyboard_policy


def _context(tmp_path: Path, **settings: object) -> PipelineContext:
    return PipelineContext(project_root=tmp_path, episode_id="ep-001", settings=dict(settings))


def _state(clips: tuple[Clip, ...], *, research: object | None = None) -> PipelineState:
    return PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="The river test"),
        scenes=(
            ScenePlan(
                scene_id="scene-001",
                title="The river test",
                narration="A person faces a dangerous public test.",
                metadata={"location_id": "riverbank"},
            ),
        ),
        timing=TimingPlan(duration_sec=float(clips[-1].end_sec)),
        clips=ClipPlan(clips=clips),
        research=research,  # type: ignore[arg-type]
    )


def _clips() -> tuple[Clip, ...]:
    return (
        Clip(
            clip_id="clip-001",
            scene_id="scene-001",
            start_sec=0,
            end_sec=3,
            narration="The accused stands beside the river.",
            visual_purpose="hook",
            metadata={"source_ids": ("src-001",)},
        ),
        Clip(
            clip_id="clip-002",
            scene_id="scene-001",
            start_sec=3,
            end_sec=6,
            narration="He moves closer to the water.",
            visual_purpose="develop",
            metadata={"source_ids": ("src-001",)},
        ),
        Clip(
            clip_id="clip-003",
            scene_id="scene-001",
            start_sec=6,
            end_sec=9,
            narration="An official watches his reaction.",
            visual_purpose="question",
            metadata={"source_ids": ("src-001",)},
        ),
        Clip(
            clip_id="clip-004",
            scene_id="scene-001",
            start_sec=9,
            end_sec=12,
            narration="But there is no machine to settle the question.",
            visual_purpose="turn",
            metadata={"source_ids": ("src-001",)},
        ),
    )


class _StoryboardAgent:
    name = "storyboard-agent"
    role = "visual_director"

    def run(self, inputs):
        if inputs.context.get("storyboard_task") is True:
            planned = inputs.context["fallback_storyboard"]["scene_storyboard"]
            return AgentResult(intent={"scene_storyboard": planned})
        return AgentResult(intent={"prompt": f"prompt for {inputs.context['clip_id']}"})


def test_storyboard_builds_a_four_shot_cinematic_progression(tmp_path: Path) -> None:
    clips = _clips()
    bundle = build_storyboard(_context(tmp_path), _state(clips, research=object()))

    cards = [bundle.shots_by_clip[clip.clip_id] for clip in clips]

    assert bundle.mode == "documentary"
    assert [card.story_function for card in cards] == [
        "establish",
        "escalate",
        "perspective_shift",
        "complication",
    ]
    assert all(card.evidence_class == "faithful_reconstruction" for card in cards)
    assert all(len(card.required_change) >= 2 for card in cards[1:])
    assert validate_storyboard(bundle, clips) == ()


def test_storyboard_forces_a_turn_when_seed_clips_are_all_generic_development(
    tmp_path: Path,
) -> None:
    clips = tuple(replace(clip, visual_purpose="develop") for clip in _clips())

    bundle = build_storyboard(_context(tmp_path), _state(clips, research=object()))

    assert [bundle.shots_by_clip[clip.clip_id].story_function for clip in clips] == [
        "establish",
        "escalate",
        "perspective_shift",
        "complication",
    ]


def test_storyboard_selects_narrative_mode_without_research_or_sources(tmp_path: Path) -> None:
    clips = tuple(replace(clip, metadata={}) for clip in _clips())

    bundle = build_storyboard(_context(tmp_path), _state(clips))

    assert bundle.mode == "narrative"
    assert bundle.shots_by_clip["clip-001"].evidence_class == "metaphorical_visual"


def test_storyboard_repairs_repeated_adjacent_compositions(tmp_path: Path) -> None:
    clips = _clips()[:2]
    bundle = build_storyboard(_context(tmp_path), _state(clips, research=object()))
    first = bundle.shots_by_clip["clip-001"]
    second = replace(
        bundle.shots_by_clip["clip-002"],
        subject=first.subject,
        action=first.action,
        shot_size=first.shot_size,
        camera_angle=first.camera_angle,
        composition=first.composition,
        evidence_class=first.evidence_class,
        motion_treatment=first.motion_treatment,
    )
    repeated = replace(bundle, shots_by_clip={**bundle.shots_by_clip, "clip-002": second})

    assert validate_storyboard(repeated, clips)
    assert validate_storyboard(repair_storyboard(repeated, clips), clips) == ()


def test_visual_retiming_merges_excess_seed_clips_without_crossing_scene_boundaries(
    tmp_path: Path,
) -> None:
    seeds = tuple(
        Clip(
            clip_id=f"seed-{index:02d}",
            scene_id="scene-001",
            start_sec=float(index * 3),
            end_sec=float((index + 1) * 3),
            narration=f"Beat {index}.",
            metadata={"source_ids": (f"src-{index}",)},
        )
        for index in range(8)
    )

    retimed = retime_clips_for_storyboard(_context(tmp_path), seeds)

    assert len(retimed) == 3
    assert (retimed[0].start_sec, retimed[-1].end_sec) == (0, 24)
    assert all(item.metadata["visual_retimed"] is True for item in retimed)
    assert retimed[0].metadata["source_clip_ids"] == ("seed-00", "seed-01", "seed-02")


def test_visual_retiming_splits_an_oversized_seed_without_losing_its_lineage(tmp_path: Path) -> None:
    source = Clip(
        clip_id="long-seed",
        scene_id="scene-001",
        start_sec=0,
        end_sec=18,
        narration="One two three four five six seven eight nine.",
        metadata={"source_ids": ("src-001",)},
    )

    retimed = retime_clips_for_storyboard(_context(tmp_path), (source,))

    assert [(item.start_sec, item.end_sec) for item in retimed] == [(0, 6), (6, 12), (12, 18)]
    assert all(item.metadata["source_clip_ids"] == ("long-seed",) for item in retimed)
    assert " ".join(item.narration or "" for item in retimed) == source.narration


def test_visual_stage_persists_storyboard_as_the_canonical_handoff(tmp_path: Path) -> None:
    state = _state(_clips())

    result = VisualStage(agents=AgentRegistry(agents={}).with_agent(_StoryboardAgent())).run(
        _context(tmp_path), state
    )

    assert result.visual_plan is not None
    assert result.visual_plan.schema_version == 3
    assert result.visual_plan.metadata["flow"] == "storyboard_prompt_asset"
    assert result.visual_plan.shots[2].story_function == "perspective_shift"
    assert result.assets is not None
    request = result.assets.requests[2]
    assert request.metadata["storyboard"]["story_function"] == "perspective_shift"
    assert request.metadata["scene_storyboard"]["roles"]
    assert (tmp_path / "cache" / "plans" / "visuals" / "storyboards" / "scene-001.json").exists()
    assert (tmp_path / "cache" / "plans" / "visuals" / "storyboards" / "scene-001.md").exists()


def test_storyboard_assigns_documentary_roles_and_scene_arc(tmp_path: Path) -> None:
    bundle = build_storyboard(_context(tmp_path), _state(_clips(), research=object()))

    scene = bundle.scenes[0]

    assert len(set(scene.role_sequence)) >= 2
    assert scene.opening_state
    assert scene.evidence_turn
    assert scene.ending_state


def test_storyboard_policy_defaults_and_caps_repair_attempts() -> None:
    assert visual_storyboard_policy({}).repair_attempts == 3
    assert visual_storyboard_policy({"quality": {"visual_storyboard": {"repair_attempts": 99}}}).repair_attempts == 10


def test_storyboard_seed_roles_follow_the_clip_context_not_a_channel_preset(tmp_path: Path) -> None:
    people = tuple(replace(clip, visual_purpose="develop") for clip in _clips())
    records = tuple(
        replace(clip, visual_purpose="develop", narration="A surviving record changes the case.")
        for clip in _clips()
    )

    people_board = build_storyboard(_context(tmp_path), _state(people, research=object()))
    records_board = build_storyboard(_context(tmp_path), _state(records, research=object()))

    assert people_board.scenes[0].role_sequence[0] == "human_action"
    assert records_board.scenes[0].role_sequence[0] == "archival_record"


def test_visual_director_can_refine_an_opt_in_scene_storyboard(tmp_path: Path) -> None:
    class StoryboardAgent:
        name = "storyboard-agent"
        role = "visual_director"

        def run(self, inputs):
            if inputs.context.get("storyboard_task") is True:
                planned = inputs.context["fallback_storyboard"]["scene_storyboard"]
                shots = [dict(item) for item in planned["shots"]]
                shots[1]["camera_angle"] = "low angle"
                return AgentResult(
                    intent={
                        "scene_storyboard": {
                            "scene_id": planned["scene_id"],
                            "objective": "Escalate pressure before changing viewpoint.",
                            "story_arc": ["establish", "escalate", "perspective_shift", "complication"],
                            "shots": shots,
                        }
                    }
                )
            return AgentResult(intent={"prompt": f"prompt for {inputs.context['clip_id']}"})

    result = VisualStage(agents=AgentRegistry(agents={}).with_agent(StoryboardAgent())).run(
        _context(tmp_path, visual_flow={"agent_storyboard": True}),
        _state(_clips()),
    )

    assert result.visual_plan is not None
    assert result.visual_plan.shots[1].camera_angle == "low angle"
    scene = result.visual_plan.scenes[0]
    cards = tuple(
        shot for shot in result.visual_plan.shots if shot.scene_id == scene.scene_id
    )
    assert scene.role_sequence == tuple(card.visual_role for card in cards)
    assert scene.visual_progression == tuple(card.subject for card in cards)
    assert scene.transition_in == cards[0].transition_in
    assert scene.transition_out == cards[-1].transition_out


def test_documentary_storyboard_blocks_when_director_fails(tmp_path: Path) -> None:
    class UnavailableDirector:
        name = "unavailable-director"
        role = "visual_director"

        def run(self, inputs):
            return AgentResult(intent={})

    with pytest.raises(VisualStageError, match="storyboard planning failed"):
        VisualStage(agents=AgentRegistry(agents={}).with_agent(UnavailableDirector())).run(
            _context(tmp_path, agents={"fallback_policy": "block"}),
            _state(_clips()),
        )


def test_scene_storyboards_checkpoint_and_resume_from_the_first_unfinished_scene(
    tmp_path: Path,
) -> None:
    scenes = (
        ScenePlan(scene_id="scene-001", title="First", narration="First scene."),
        ScenePlan(scene_id="scene-002", title="Second", narration="Second scene."),
    )
    clips = (
        Clip(
            clip_id="clip-001",
            scene_id="scene-001",
            start_sec=0,
            end_sec=3,
            narration="The first documented decision is made.",
            metadata={"source_ids": ("src-001",)},
        ),
        Clip(
            clip_id="clip-002",
            scene_id="scene-002",
            start_sec=3,
            end_sec=6,
            narration="The second documented consequence follows.",
            metadata={"source_ids": ("src-001",)},
        ),
    )
    state = PipelineState(
        episode=EpisodePlan(episode_id="ep-001", title="Checkpoint test"),
        scenes=scenes,
        timing=TimingPlan(duration_sec=6),
        clips=ClipPlan(clips=clips),
    )

    class CheckpointAgent:
        name = "checkpoint-agent"
        role = "visual_director"

        def __init__(self, *, fail_scene: str | None = None) -> None:
            self.fail_scene = fail_scene
            self.scene_calls: list[str] = []

        def run(self, inputs):
            if inputs.context.get("storyboard_task") is True:
                scene_id = inputs.context["scene"]["scene_id"]
                self.scene_calls.append(scene_id)
                if scene_id == self.fail_scene:
                    raise RuntimeError("simulated interruption")
                return AgentResult(
                    intent={"scene_storyboard": inputs.context["fallback_storyboard"]["scene_storyboard"]}
                )
            return AgentResult(intent={"prompt": f"prompt for {inputs.context['clip_id']}"})

    context = _context(tmp_path, visual_story_mode="documentary")
    interrupted = CheckpointAgent(fail_scene="scene-002")
    with pytest.raises(VisualStageError, match="scene-002"):
        VisualStage(agents=AgentRegistry(agents={}).with_agent(interrupted)).run(context, state)

    first_board = tmp_path / "cache" / "plans" / "visuals" / "storyboards" / "scene-001.json"
    manifest = tmp_path / "cache" / "plans" / "visuals" / "storyboard-manifest.json"
    assert first_board.exists()
    assert manifest.exists()

    resumed = CheckpointAgent()
    result = VisualStage(agents=AgentRegistry(agents={}).with_agent(resumed)).run(context, state)

    assert resumed.scene_calls == ["scene-002"]
    assert (tmp_path / "cache" / "plans" / "visuals" / "storyboards" / "scene-002.json").exists()
    assert result.visual_plan is not None
    first_scene = result.visual_plan.scenes[0]
    first_cards = tuple(
        shot for shot in result.visual_plan.shots if shot.scene_id == first_scene.scene_id
    )
    assert first_scene.role_sequence == tuple(card.visual_role for card in first_cards)


def test_visual_stage_blocks_when_repair_cannot_restore_coverage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    state = _state(_clips(), research=object())
    from obify.pipeline.stages.prepare.visuals import stage as stage_module

    original = stage_module.build_storyboard

    def incomplete(*args: object, **kwargs: object):
        bundle = original(*args, **kwargs)
        return replace(bundle, shots_by_clip={})

    monkeypatch.setattr(stage_module, "build_storyboard", incomplete)

    with pytest.raises(VisualStageError, match="Storyboard flow"):
        VisualStage(agents=AgentRegistry(agents={}).with_agent(_StoryboardAgent())).run(
            _context(tmp_path), state
        )
