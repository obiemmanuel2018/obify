from __future__ import annotations

from dataclasses import dataclass, replace

from obify.pipeline.contracts.context import PipelineContext
from obify.pipeline.contracts.state import PipelineState

from .cue_building import (
    TimingAlignmentError,
    build_alignment_cues,
    build_estimated_cues,
    validate_cues,
)
from .scene_timing import apply_timing_to_scenes

__all__ = ["TimingAlignmentError", "TimingStage"]


@dataclass(frozen=True)
class TimingStage:
    """Reconcile the script and voiceover into the episode timeline."""

    name: str = "timing"

    def run(self, context: PipelineContext, state: PipelineState) -> PipelineState:
        del context
        timing = state.require_timing()
        script = state.require_script()
        if timing.cues:
            return apply_timing_to_scenes(state, timing)

        cues = build_alignment_cues(
            state.voiceover_alignment,
            duration_sec=timing.duration_sec,
        )
        if state.voiceover_alignment is not None and not cues and script.segments:
            raise TimingAlignmentError(
                "voiceover alignment exists but cannot be mapped to script scenes"
            )
        allocation = "voiceover_alignment" if cues else "estimated-proportional"
        cues = cues or build_estimated_cues(script.segments, timing.duration_sec)
        validate_cues(cues, duration_sec=timing.duration_sec)
        reconciled = replace(
            timing,
            cues=cues,
            metadata={**timing.metadata, "stage": self.name, "allocation": allocation},
        )
        if state.timing != reconciled:
            state = replace(
                state,
                clips=None,
                asset_decisions=None,
                assets=None,
                characters=None,
                motion=None,
                render=None,
                assembly=None,
                review=None,
                approval=None,
            )
        return apply_timing_to_scenes(state.with_timing(reconciled), reconciled)
