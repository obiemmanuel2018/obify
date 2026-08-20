from __future__ import annotations

from dataclasses import dataclass, replace

from obify.domain import ScenePlan, ScriptSegment, TimingCue, TimingPlan, VoiceoverAlignment
from obify.pipeline.context import PipelineContext
from obify.pipeline.state import PipelineState


class TimingAlignmentError(RuntimeError):
    """Raised when voiceover timing cannot safely drive the production timeline."""


@dataclass(frozen=True)
class TimingStage:
    """Reconcile script, scenes, and voiceover into concrete timeline cues."""

    name: str = "timing"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        timing = state.require_timing()
        script = state.require_script()
        if timing.cues:
            return _apply_timing_to_scenes(state, timing)

        alignment_cues = _cues_from_alignment(
            state.voiceover_alignment, duration_sec=timing.duration_sec
        )
        if state.voiceover_alignment is not None and not alignment_cues and script.segments:
            raise TimingAlignmentError(
                "voiceover alignment exists but cannot be mapped to script scenes"
            )
        cues = alignment_cues or _allocate_cues(script.segments, timing.duration_sec)
        _validate_cues(cues, duration_sec=timing.duration_sec)
        allocation = "voiceover_alignment" if alignment_cues else "estimated-proportional"
        reconciled = TimingPlan(
            duration_sec=timing.duration_sec,
            cues=cues,
            source=timing.source,
            voiceover=timing.voiceover,
            metadata={**timing.metadata, "stage": self.name, "allocation": allocation},
        )
        if state.timing != reconciled:
            state = replace(
                state,
                clips=None,
                asset_decisions=None,
                assets=None,
                character_plan=None,
                continuity=None,
                motion=None,
                render=None,
                assembly=None,
                review=None,
                approval=None,
            )
        return _apply_timing_to_scenes(state.with_timing(reconciled), reconciled)


def _cues_from_alignment(
    alignment: VoiceoverAlignment | None, *, duration_sec: float
) -> tuple[TimingCue, ...]:
    if alignment is None or not alignment.segments:
        return ()
    cues: list[TimingCue] = []
    segments = tuple(alignment.segments)
    for index, segment in enumerate(segments, start=1):
        if not segment.scene_id:
            return ()
        coverage_end_sec = (
            segments[index].start_sec
            if index < len(segments)
            else max(segment.end_sec, duration_sec)
        )
        cues.append(
            TimingCue(
                cue_id=f"cue-{index:03d}",
                scene_id=segment.scene_id,
                script_segment_id=segment.script_segment_id,
                start_sec=segment.start_sec,
                end_sec=coverage_end_sec,
                text=segment.text,
                confidence=segment.confidence,
                metadata={
                    **segment.metadata,
                    "allocation": "voiceover_alignment",
                    "alignment_source": alignment.source,
                    "spoken_start_sec": segment.start_sec,
                    "spoken_end_sec": segment.end_sec,
                    "coverage_end_sec": coverage_end_sec,
                },
            )
        )
    return tuple(cues)


def _validate_cues(cues: tuple[TimingCue, ...], *, duration_sec: float) -> None:
    if not cues:
        return
    previous_end = -0.001
    for cue in cues:
        if cue.start_sec < 0:
            raise TimingAlignmentError(f"timing cue {cue.cue_id} starts before 0s")
        if cue.end_sec <= cue.start_sec:
            raise TimingAlignmentError(f"timing cue {cue.cue_id} has non-positive duration")
        if cue.start_sec < previous_end - 0.05:
            raise TimingAlignmentError(f"timing cue {cue.cue_id} overlaps the previous cue")
        previous_end = cue.end_sec
    if cues[-1].end_sec > duration_sec + 0.25:
        raise TimingAlignmentError(
            f"timing cue {cues[-1].cue_id} ends after voiceover duration ({cues[-1].end_sec:.2f}s > {duration_sec:.2f}s)"
        )


def _allocate_cues(
    segments: tuple[ScriptSegment, ...], duration_sec: float
) -> tuple[TimingCue, ...]:
    if not segments:
        return ()

    weights = tuple(
        segment.estimated_duration_sec
        if segment.estimated_duration_sec is not None
        else max(1.0, float(len(segment.text.split())))
        for segment in segments
    )
    total_weight = sum(weights) or float(len(segments))
    cursor = 0.0
    cues: list[TimingCue] = []
    for index, segment in enumerate(segments):
        if index == len(segments) - 1:
            end = duration_sec
        else:
            end = round(cursor + duration_sec * (weights[index] / total_weight), 2)
        cues.append(
            TimingCue(
                cue_id=f"cue-{index + 1:03d}",
                scene_id=segment.scene_id,
                script_segment_id=segment.segment_id,
                start_sec=round(cursor, 2),
                end_sec=round(end, 2),
                text=segment.text,
                confidence=0.6,
                metadata={"allocation": "estimated-proportional"},
            )
        )
        cursor = end
    return tuple(cues)


def _apply_timing_to_scenes(state: PipelineState, timing: TimingPlan) -> PipelineState:
    if not state.scenes:
        return state

    cue_by_segment = {cue.script_segment_id: cue for cue in timing.cues if cue.script_segment_id}
    cue_by_scene = {cue.scene_id: cue for cue in timing.cues}
    scenes = tuple(
        _apply_scene_timing(
            scene, _cue_for_scene(scene, cue_by_segment=cue_by_segment, cue_by_scene=cue_by_scene)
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
