from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from obify.domain import (
    SceneBeat,
    ScenePlan,
    ScriptPlan,
    ScriptSegment,
    TimingCue,
    TimingPlan,
    VoiceoverAlignment,
    VoiceoverAlignmentSegment,
)
from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState
from obify.pipeline.stages.prepare.timing.cue_building import TimingAlignmentError, validate_cues
from obify.pipeline.stages.prepare.timing.timing_stage import TimingStage


def _context(tmp_path: Path) -> PipelineContext:
    return PipelineContext(project_root=tmp_path, episode_id="ep-001", settings={})


def _state(
    *,
    timing: TimingPlan,
    segments: tuple[ScriptSegment, ...],
    scenes: tuple[ScenePlan, ...] = (),
    alignment: VoiceoverAlignment | None = None,
) -> PipelineState:
    return PipelineState(
        script=ScriptPlan(title="Test", segments=segments),
        scenes=scenes,
        timing=timing,
        voiceover_alignment=alignment,
    )


def test_voiceover_alignment_builds_cues_and_extends_coverage_to_duration(
    tmp_path: Path,
) -> None:
    segments = (
        ScriptSegment("segment-1", "scene-1", "First line."),
        ScriptSegment("segment-2", "scene-2", "Second line."),
    )
    alignment = VoiceoverAlignment(
        voiceover_asset_id="voice-1",
        duration_sec=8.0,
        source="test-provider",
        segments=(
            VoiceoverAlignmentSegment("aligned-1", 0.0, 2.0, "First line.", "scene-1", "segment-1"),
            VoiceoverAlignmentSegment("aligned-2", 2.0, 5.5, "Second line.", "scene-2", "segment-2"),
        ),
    )

    result = TimingStage().run(
        _context(tmp_path),
        _state(timing=TimingPlan(duration_sec=8.0), segments=segments, alignment=alignment),
    )

    assert result.require_timing().metadata["allocation"] == "voiceover_alignment"
    assert [(cue.start_sec, cue.end_sec) for cue in result.require_timing().cues] == [
        (0.0, 2.0),
        (2.0, 8.0),
    ]


def test_missing_alignment_allocates_cues_proportionally(tmp_path: Path) -> None:
    segments = (
        ScriptSegment("segment-1", "scene-1", "short", estimated_duration_sec=1.0),
        ScriptSegment("segment-2", "scene-2", "long", estimated_duration_sec=3.0),
    )

    result = TimingStage().run(
        _context(tmp_path),
        _state(timing=TimingPlan(duration_sec=8.0), segments=segments),
    )

    assert result.require_timing().metadata["allocation"] == "estimated-proportional"
    assert [(cue.start_sec, cue.end_sec) for cue in result.require_timing().cues] == [
        (0.0, 2.0),
        (2.0, 8.0),
    ]


@pytest.mark.parametrize(
    ("cue", "message"),
    [
        (TimingCue("cue-1", "scene-1", -1.0, 1.0), "starts before 0s"),
        (TimingCue("cue-1", "scene-1", 1.0, 1.0), "non-positive duration"),
        (TimingCue("cue-2", "scene-1", 0.5, 2.0), "overlaps"),
        (TimingCue("cue-1", "scene-1", 0.0, 8.5), "ends after voiceover duration"),
    ],
)
def test_invalid_cues_raise_alignment_error(cue: TimingCue, message: str) -> None:
    cues = (cue,) if cue.cue_id == "cue-1" else (
        TimingCue("cue-1", "scene-1", 0.0, 1.0),
        cue,
    )

    with pytest.raises(TimingAlignmentError, match=message):
        validate_cues(cues, duration_sec=8.0)


def test_scene_timing_preserves_explicit_beat_times(tmp_path: Path) -> None:
    beat = SceneBeat("beat-1", "Existing beat", "Description", start_sec=1.0, end_sec=2.0)
    scene = ScenePlan(
        scene_id="scene-1",
        title="Scene",
        narration="Narration",
        script_segment_ids=("segment-1",),
        beats=(beat,),
    )
    segment = ScriptSegment("segment-1", "scene-1", "Narration")

    result = TimingStage().run(
        _context(tmp_path),
        _state(
            timing=TimingPlan(
                duration_sec=8.0,
                cues=(TimingCue("cue-1", "scene-1", 0.0, 8.0, script_segment_id="segment-1"),),
            ),
            segments=(segment,),
            scenes=(scene,),
        ),
    )

    updated_scene = result.scenes[0]
    assert updated_scene.actual_duration_sec == 8.0
    assert updated_scene.metadata["start_sec"] == 0.0
    assert updated_scene.metadata["end_sec"] == 8.0
    assert (updated_scene.beats[0].start_sec, updated_scene.beats[0].end_sec) == (1.0, 2.0)


def test_existing_cues_are_idempotent(tmp_path: Path) -> None:
    timing = TimingPlan(
        duration_sec=8.0,
        cues=(TimingCue("cue-1", "scene-1", 0.0, 8.0),),
    )
    state = _state(
        timing=timing,
        segments=(ScriptSegment("segment-1", "scene-1", "Narration"),),
    )

    result = TimingStage().run(_context(tmp_path), state)

    assert result.timing is timing


def test_changed_timing_clears_downstream_state(tmp_path: Path) -> None:
    state = _state(
        timing=TimingPlan(duration_sec=8.0),
        segments=(ScriptSegment("segment-1", "scene-1", "Narration"),),
    )
    state = replace(
        state,
        clips=object(),
        asset_decisions=object(),
        assets=object(),
        characters=object(),
        motion=object(),
        render=object(),
        assembly=object(),
        review=object(),
        approval=object(),
    )

    result = TimingStage().run(_context(tmp_path), state)

    assert result.clips is None
    assert result.asset_decisions is None
    assert result.assets is None
    assert result.characters is None
    assert result.motion is None
    assert result.render is None
    assert result.assembly is None
    assert result.review is None
    assert result.approval is None
