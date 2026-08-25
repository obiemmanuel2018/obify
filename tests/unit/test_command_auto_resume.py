from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest
from click import ClickException

from obify.app.cli import commands
from obify.domain import RetentionPlan, RetentionSceneBeat, ScriptPlan, ScriptSegment
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.runtime.milestones import MilestoneStage
from obify.pipeline.runtime.persistence import PipelineRehydrationError
from obify.pipeline.production.presets import ProductionPipelineOptions
from obify.pipeline.stages.plan.story.script_stage import (
    _audience_synopsis,
    _with_script_retention_metadata,
)
from obify.pipeline.contracts.state import PipelineState


@dataclass(frozen=True)
class _RecordingStage:
    name: str
    calls: list[str]

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        del context
        self.calls.append(self.name)
        return state.with_artifact(f"ran_{self.name}", True)


def test_milestone_regeneration_does_not_mix_cached_substeps(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cache_flags: list[bool] = []

    def execute(step, context, state, *, allow_cache=True):
        del step, context
        cache_flags.append(allow_cache)
        return state, False

    monkeypatch.setattr("obify.pipeline.runtime.milestones.execute_pipeline_stage", execute)
    milestone = MilestoneStage(
        "story",
        (
            _RecordingStage("script", []),
            _RecordingStage("script_quality", []),
        ),
        persist_substeps=False,
    )

    milestone.run(
        PipelineContext(project_root=tmp_path / "episode", episode_id="episode"),
        PipelineState(),
    )

    assert cache_flags == [False, False]


@pytest.mark.parametrize(
    ("start_after", "stop_after", "completed", "expected"),
    (
        (None, "plan_validation", {"plan_foundation", "story"}, ("plan_validation",)),
        (
            "plan_validation",
                "assets",
                {"voiceover", "timing"},
                ("visual", "characters", "assets"),
            ),
        ("assets", "finalize", {"render"}, ("finalize",)),
        ("finalize", "review", {"review"}, ()),
    ),
)
def test_guided_commands_resume_at_first_incomplete_milestone(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    start_after: str | None,
    stop_after: str,
    completed: set[str],
    expected: tuple[str, ...],
) -> None:
    calls: list[str] = []
    stages = tuple(_RecordingStage(name, calls) for name in commands.PRODUCTION_STAGE_ORDER)
    monkeypatch.setattr(commands, "build_production_stages", lambda _options: stages)
    monkeypatch.setattr(
        commands,
        "stage_is_complete",
        lambda _state, stage_name: stage_name in completed,
    )
    context = PipelineContext(project_root=tmp_path / "episode", episode_id="episode")

    result = commands._run_production_until(
        context,
        options=ProductionPipelineOptions(),
        stop_after=stop_after,
        initial_state=PipelineState(),
        start_after=start_after,
    )

    assert calls == list(expected)
    assert all(result.artifacts[f"ran_{name}"] is True for name in expected)


def test_optional_command_cache_regenerates_when_rehydration_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    context = PipelineContext(project_root=tmp_path / "episode", episode_id="episode")
    monkeypatch.setattr(
        commands,
        "load_state_from_plans",
        lambda _context: (_ for _ in ()).throw(PipelineRehydrationError("broken cache")),
    )

    state = commands._load_optional_pipeline_state(context, command="plan")

    assert state == PipelineState()
    assert "cache: plan could not load saved state" in capsys.readouterr().out


def test_rerunning_prepare_invalidates_only_downstream_render_and_review() -> None:
    state = PipelineState(
        render=object(),  # type: ignore[arg-type]
        assembly=object(),  # type: ignore[arg-type]
        review=object(),  # type: ignore[arg-type]
    )

    invalidated = commands._invalidate_downstream_state(state, first_stage="assets")

    assert invalidated.render is None
    assert invalidated.assembly is None
    assert invalidated.review is None


def test_blocked_story_cache_resumes_at_story_and_clears_its_outputs() -> None:
    state = PipelineState(
        production_brief=SimpleNamespace(
            title="Clean title",
            premise="Clean premise",
            hook="Clean hook",
            story_arc=(),
            research_need="deep",
        ),
        research=object(),  # type: ignore[arg-type]
        retention=object(),  # type: ignore[arg-type]
        editorial=object(),  # type: ignore[arg-type]
        script=SimpleNamespace(metadata={"script_quality_status": "blocked"}),
        scenes=(object(),),  # type: ignore[arg-type]
        publish_package=object(),  # type: ignore[arg-type]
        artifacts={
            "script_quality": {"status": "blocked"},
            "plan_quality": {"status": "blocked"},
            "production_gate": {"ready": False},
        },
    )
    stages = tuple(SimpleNamespace(name=name) for name in commands.PRODUCTION_STAGE_ORDER[:3])

    assert commands._completed_stage_prefix_count(stages, state) == 1

    invalidated = commands._invalidate_downstream_state(state, first_stage="story")
    assert invalidated.retention is None
    assert invalidated.editorial is None
    assert invalidated.script is None
    assert invalidated.scenes == ()
    assert invalidated.publish_package is None
    assert "script_quality" not in invalidated.artifacts
    assert "production_gate" not in invalidated.artifacts


def test_corrupt_foundation_cache_is_not_reused() -> None:
    state = PipelineState(
        production_brief=SimpleNamespace(
            title="\ufeffCorrupt title",
            premise="Premise",
            hook="Hook",
            story_arc=(),
            research_need="none",
        )
    )

    assert commands.stage_is_complete(state, "plan_foundation") is False


def test_project_source_text_strips_utf8_bom(tmp_path: Path) -> None:
    source = tmp_path / "input.md"
    source.write_text("\ufeff# Clean title\n\nClean prompt.", encoding="utf-8")

    text = commands._project_source_text(
        tmp_path,
        config={"source_file": "input.md"},
        v2_config={},
    )

    assert text == "# Clean title\n\nClean prompt."


def test_script_fallback_synopsis_excludes_production_instructions() -> None:
    segments = (
        ScriptSegment("seg-001", "scene-001", "A healed skull reveals that the patient lived."),
        ScriptSegment("seg-002", "scene-002", "The evidence changes how we see ancient care."),
    )

    synopsis = _audience_synopsis(
        "# Brief\n\nCreate a documentary.\n\nCold open: a skull.",
        episode=SimpleNamespace(title="Ancient Surgery"),
        segments=segments,
    )

    assert synopsis.startswith("A healed skull")
    assert "Create a" not in synopsis


def test_retention_beats_are_spread_across_longer_scripts() -> None:
    beats = tuple(
        RetentionSceneBeat(
            beat_id=f"beat-{index}",
            role=f"role-{index}",
            viewer_question=f"Question {index}?",
            tension=f"Tension {index}",
            transition_hook=f"Transition {index}",
        )
        for index in range(1, 7)
    )
    retention = RetentionPlan(
        core_question="Core?",
        opening_hook="Opening",
        viewer_implication="Implication",
        scene_beats=beats,
    )
    script = ScriptPlan(
        title="Episode",
        segments=tuple(
            ScriptSegment(f"seg-{index}", f"scene-{index}", f"Segment {index}")
            for index in range(1, 17)
        ),
    )

    updated = _with_script_retention_metadata(script, retention)
    questions = [segment.metadata["viewer_question"] for segment in updated.segments]

    assert max(questions.count(question) for question in set(questions)) == 3
    assert questions[-1] == "Question 6?"


def test_review_requires_finalized_render_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    context = PipelineContext(project_root=tmp_path / "episode", episode_id="episode")
    cached = PipelineState(
        episode=object(),  # type: ignore[arg-type]
        script=object(),  # type: ignore[arg-type]
        scenes=(object(),),  # type: ignore[arg-type]
    )
    monkeypatch.setattr(commands, "load_state_from_plans", lambda _context: cached)

    with pytest.raises(ClickException, match="review requires a finalized render"):
        commands._load_required_pipeline_state(
            context,
            command="review",
            episode=context.project.root,
        )
