from __future__ import annotations

from dataclasses import replace

from obify.domain import ScenePlan, TimingCue, TimingPlan
from obify.pipeline.contracts.state import PipelineState


def apply_timing_to_scenes(state: PipelineState, timing: TimingPlan) -> PipelineState:
    if not state.scenes:
        return state

    cue_by_segment = {cue.script_segment_id: cue for cue in timing.cues if cue.script_segment_id}
    cue_by_scene = {cue.scene_id: cue for cue in timing.cues}
    scenes = tuple(
        _apply_scene_timing(
            scene,
            _cue_for_scene(scene, cue_by_segment=cue_by_segment, cue_by_scene=cue_by_scene),
        )
        for scene in state.scenes
    )
    return state.with_scenes(scenes)


def _cue_for_scene(
    scene: ScenePlan,
    *,
    cue_by_segment: dict[str, TimingCue],
    cue_by_scene: dict[str, TimingCue],
) -> TimingCue | None:
    for segment_id in scene.script_segment_ids:
        cue = cue_by_segment.get(segment_id)
        if cue is not None:
            return cue
    return cue_by_scene.get(scene.scene_id)


def _apply_scene_timing(scene: ScenePlan, cue: TimingCue | None) -> ScenePlan:
    if cue is None:
        return scene

    beats = tuple(
        replace(
            beat,
            start_sec=cue.start_sec if beat.start_sec is None else beat.start_sec,
            end_sec=cue.end_sec if beat.end_sec is None else beat.end_sec,
        )
        for beat in scene.beats
    )
    return replace(
        scene,
        beats=beats,
        actual_duration_sec=cue.duration_sec,
        metadata={**scene.metadata, "start_sec": cue.start_sec, "end_sec": cue.end_sec},
    )
