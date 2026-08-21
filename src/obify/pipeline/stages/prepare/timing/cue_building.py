from __future__ import annotations

from obify.domain import ScriptSegment, TimingCue, VoiceoverAlignment


class TimingAlignmentError(RuntimeError):
    """Raised when voiceover timing cannot safely drive the production timeline."""


def build_alignment_cues(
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


def build_estimated_cues(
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
        end = (
            duration_sec
            if index == len(segments) - 1
            else round(cursor + duration_sec * (weights[index] / total_weight), 2)
        )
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


def validate_cues(cues: tuple[TimingCue, ...], *, duration_sec: float) -> None:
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
            f"timing cue {cues[-1].cue_id} ends after voiceover duration "
            f"({cues[-1].end_sec:.2f}s > {duration_sec:.2f}s)"
        )
