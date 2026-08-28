"""Resolution, validation, and creator-facing export for editorial sound timelines."""

from __future__ import annotations

from pathlib import Path

from obify.domain import SoundCue, SoundDirectionPlan, SoundTimeline, TimingCue, TimingPlan
from obify.pipeline.contracts.context import PipelineContext


class SoundTimelineError(ValueError):
    """Raised when an editorial sound plan cannot become a safe timeline."""


def resolve_sound_timeline(direction: SoundDirectionPlan, timing: TimingPlan) -> SoundTimeline:
    by_segment = {cue.script_segment_id: cue for cue in timing.cues if cue.script_segment_id}
    resolved: list[SoundCue] = []
    for direction_cue in direction.cues:
        if direction_cue.playback_mode in {"music_only", "sfx_only", "silence"}:
            anchor = _require_anchor(by_segment, direction_cue.pause_after_segment_id, direction_cue.cue_id)
            start = _spoken_end(anchor)
            end = anchor.end_sec
            expected = float(direction_cue.pause_duration_sec or 0.0)
            if end - start + 0.05 < expected:
                raise SoundTimelineError(
                    f"{direction_cue.cue_id}: reserved narration gap is shorter than requested pause."
                )
            metadata = {"anchor_segment_id": direction_cue.pause_after_segment_id, "voice_gap": True}
        else:
            start = _boundary_time(by_segment, direction_cue.start_after_segment_id, default=0.0)
            end = _boundary_time(
                by_segment, direction_cue.end_after_segment_id, default=timing.duration_sec
            )
            metadata = {
                "start_after_segment_id": direction_cue.start_after_segment_id,
                "end_after_segment_id": direction_cue.end_after_segment_id,
            }
        if end <= start:
            raise SoundTimelineError(f"{direction_cue.cue_id}: cue has non-positive duration.")
        resolved.append(
            SoundCue(
                cue_id=direction_cue.cue_id,
                kind=direction_cue.kind,
                playback_mode=direction_cue.playback_mode,
                start_sec=round(start, 3),
                end_sec=round(end, 3),
                story_purpose=direction_cue.story_purpose,
                mood=direction_cue.mood,
                prompt=direction_cue.prompt,
                metadata=metadata,
            )
        )
    timeline = SoundTimeline(
        duration_sec=timing.duration_sec,
        cues=tuple(resolved),
        source=direction.source,
        diagnostics=direction.diagnostics,
        metadata={"timeline_contract_version": 1},
    )
    validate_sound_timeline(timeline)
    return timeline


def validate_sound_timeline(timeline: SoundTimeline) -> None:
    cues = tuple(sorted(timeline.cues, key=lambda cue: (cue.start_sec, cue.end_sec, cue.cue_id)))
    for cue in cues:
        if cue.start_sec < 0 or cue.end_sec <= cue.start_sec or cue.end_sec > timeline.duration_sec + 0.05:
            raise SoundTimelineError(f"{cue.cue_id}: cue lies outside the episode timeline.")
        if cue.playback_mode in {"music_only", "sfx_only", "silence"} and not cue.story_purpose.strip():
            raise SoundTimelineError(f"{cue.cue_id}: non-voice cue requires a dramatic purpose.")
        if cue.playback_mode == "silence" and cue.kind != "silence":
            raise SoundTimelineError(f"{cue.cue_id}: silence mode must use silence kind.")
        if cue.playback_mode == "music_only" and cue.kind != "music":
            raise SoundTimelineError(f"{cue.cue_id}: music-only mode must use music kind.")
        if cue.playback_mode == "sfx_only" and cue.kind != "sfx":
            raise SoundTimelineError(f"{cue.cue_id}: sfx-only mode must use sfx kind.")
        if cue.playback_mode in {"music_only", "sfx_only", "silence"} and cue.metadata.get("voice_gap") is not True:
            raise SoundTimelineError(f"{cue.cue_id}: non-voice cue has no reserved narration gap.")
    for index, left in enumerate(cues):
        for right in cues[index + 1 :]:
            if right.start_sec >= left.end_sec:
                break
            if not _overlaps(left, right):
                continue
            kinds = {left.kind, right.kind}
            if "silence" in kinds:
                raise SoundTimelineError(f"{left.cue_id}/{right.cue_id}: sound overlaps a silence cue.")
            if "music" in kinds:
                raise SoundTimelineError(
                    f"{left.cue_id}/{right.cue_id}: music may not overlap music, ambience, or SFX."
                )


def sound_design_from_timeline(timeline: SoundTimeline) -> dict[str, object]:
    """Compatibility bridge for the existing asset-request layer."""

    music_beds = []
    ambience_beds = []
    sfx_moments = []
    for cue in timeline.cues:
        if cue.kind == "music":
            music_beds.append(_bed(cue))
        elif cue.kind == "ambience":
            ambience_beds.append(_bed(cue))
        elif cue.kind == "sfx":
            sfx_moments.append(
                {
                    **_bed(cue),
                    "duration_sec": cue.end_sec - cue.start_sec,
                    "time_hint": "timeline",
                    "anchor_text": cue.story_purpose,
                }
            )
    return {
        "source": timeline.source,
        "music_beds": tuple(music_beds),
        "ambience_beds": tuple(ambience_beds),
        "sfx_moments": tuple(sfx_moments),
        "mix_notes": {"voice_priority": "highest", "timeline_contract_version": 1},
    }


def write_sound_timeline_markdown(context: PipelineContext, timeline: SoundTimeline) -> Path:
    path = context.cache.plan_artifact("sound-timeline").with_suffix(".md")
    lines = ["# Editorial Sound Timeline", "", f"Duration: {timeline.duration_sec:.2f}s", ""]
    if not timeline.cues:
        lines.extend(("Narration only. No generated music, ambience, or SFX is planned.", ""))
    else:
        lines.extend(("| Time | Playback | Sound | Purpose | Mood |", "| --- | --- | --- | --- | --- |"))
        for cue in timeline.cues:
            lines.append(
                f"| {_time(cue.start_sec)}–{_time(cue.end_sec)} | {cue.playback_mode} | "
                f"{cue.kind} | {cue.story_purpose} | {cue.mood or '—'} |"
            )
        lines.append("")
    if timeline.diagnostics:
        lines.extend(("## Diagnostics", ""))
        lines.extend(f"- {item.get('message') or item.get('reason') or item}" for item in timeline.diagnostics)
        lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def _bed(cue: SoundCue) -> dict[str, object]:
    return {
        "id": cue.cue_id,
        "sound_cue_id": cue.cue_id,
        "playback_mode": cue.playback_mode,
        "story_purpose": cue.story_purpose,
        "start_sec": cue.start_sec,
        "end_sec": cue.end_sec,
        "prompt": cue.prompt,
        "mood": cue.mood,
        "required": True,
        "duck_under_voiceover": cue.playback_mode == "under_voiceover",
    }


def _boundary_time(by_segment: dict[str, TimingCue], segment_id: str | None, *, default: float) -> float:
    if not segment_id:
        return default
    return _spoken_end(_require_anchor(by_segment, segment_id, "sound cue"))


def _require_anchor(by_segment: dict[str, TimingCue], segment_id: str | None, cue_id: str) -> TimingCue:
    if not segment_id or segment_id not in by_segment:
        raise SoundTimelineError(f"{cue_id}: cannot resolve its script-segment anchor.")
    return by_segment[segment_id]


def _spoken_end(cue: TimingCue) -> float:
    value = cue.metadata.get("spoken_end_sec")
    return float(value) if isinstance(value, (int, float)) else cue.end_sec


def _overlaps(left: SoundCue, right: SoundCue) -> bool:
    return left.start_sec < right.end_sec and right.start_sec < left.end_sec


def _time(value: float) -> str:
    minutes, seconds = divmod(max(0.0, value), 60)
    return f"{int(minutes):02d}:{seconds:05.2f}"
