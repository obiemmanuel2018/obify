from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from obify.core.timeline import EditTimeline, TimelineClip, TimelineTransition


TIMELINE_TOLERANCE_SEC = 0.001
VISUAL_GAP_TOLERANCE_SEC = 0.05


@dataclass(frozen=True)
class TimelineQAIssue:
    level: str
    check: str
    message: str
    clip_id: str | None = None
    scene_id: str | None = None
    track: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {key: value for key, value in asdict(self).items() if value is not None}


@dataclass(frozen=True)
class TimelineQAReport:
    title: str
    slug: str
    duration_sec: float
    issues: tuple[TimelineQAIssue, ...]

    @property
    def errors(self) -> list[TimelineQAIssue]:
        return [issue for issue in self.issues if issue.level == "error"]

    @property
    def warnings(self) -> list[TimelineQAIssue]:
        return [issue for issue in self.issues if issue.level == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def summary(self) -> str:
        if self.ok and not self.warnings:
            return "OK: timeline is ready"
        if self.ok:
            return f"OK: timeline has {len(self.warnings)} warning(s)"
        return f"FAILED: timeline has {len(self.errors)} error(s)"

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "slug": self.slug,
            "duration_sec": self.duration_sec,
            "ok": self.ok,
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "summary": self.summary(),
            "issues": [issue.to_dict() for issue in self.issues],
        }


def check_timeline_quality(timeline: EditTimeline) -> TimelineQAReport:
    issues: list[TimelineQAIssue] = []
    clips = timeline.clips()
    clip_ids = {clip.id for clip in clips}

    _check_duplicate_clip_ids(clips, issues)
    _check_clip_sources(clips, issues)
    _check_video_coverage(timeline, issues)
    _check_voiceover_overlaps(timeline, issues)
    _check_transitions(timeline.transitions, clip_ids, issues)
    _check_markers(timeline, issues)

    return TimelineQAReport(
        title=timeline.title,
        slug=timeline.slug,
        duration_sec=timeline.duration_sec,
        issues=tuple(issues),
    )


def _check_duplicate_clip_ids(
    clips: tuple[TimelineClip, ...],
    issues: list[TimelineQAIssue],
) -> None:
    seen: set[str] = set()
    duplicates: set[str] = set()
    for clip in clips:
        if clip.id in seen:
            duplicates.add(clip.id)
        seen.add(clip.id)
    for clip_id in sorted(duplicates):
        _issue(issues, "error", "duplicate_clip_id", f"duplicate timeline clip id: {clip_id}", clip_id=clip_id)


def _check_clip_sources(
    clips: tuple[TimelineClip, ...],
    issues: list[TimelineQAIssue],
) -> None:
    for clip in clips:
        if clip.kind in {"hold", "silence"}:
            continue
        path = clip.source_path
        if path is None:
            _issue(issues, "error", "missing_source", "clip has no source path", clip=clip)
            continue
        if not path.exists():
            _issue(issues, "error", "missing_source", f"missing source file: {path}", clip=clip)
            continue
        if not path.is_file():
            _issue(issues, "error", "invalid_source", f"source is not a file: {path}", clip=clip)
            continue
        if path.stat().st_size <= 0:
            _issue(issues, "error", "empty_source", f"source file is empty: {path}", clip=clip)


def _check_video_coverage(timeline: EditTimeline, issues: list[TimelineQAIssue]) -> None:
    for track in timeline.video_tracks:
        clips = sorted(track.clips, key=lambda clip: (clip.start_sec, clip.end_sec, clip.id))
        if not clips:
            _issue(
                issues,
                "error",
                "visual_coverage",
                f"video track has no clips: {track.id}",
                track=track.id,
            )
            continue
        expected_start = 0.0
        for clip in clips:
            gap = clip.start_sec - expected_start
            if gap > VISUAL_GAP_TOLERANCE_SEC:
                _issue(
                    issues,
                    "error",
                    "visual_gap",
                    (
                        f"video gap on {track.id}: {expected_start:.3f}s to "
                        f"{clip.start_sec:.3f}s"
                    ),
                    clip=clip,
                )
            overlap = expected_start - clip.start_sec
            if overlap > TIMELINE_TOLERANCE_SEC:
                _issue(
                    issues,
                    "error",
                    "visual_overlap",
                    (
                        f"video overlap on {track.id}: {clip.id} starts at "
                        f"{clip.start_sec:.3f}s before previous end {expected_start:.3f}s"
                    ),
                    clip=clip,
                )
            expected_start = max(expected_start, clip.end_sec)
        tail_gap = timeline.duration_sec - expected_start
        if tail_gap > VISUAL_GAP_TOLERANCE_SEC:
            _issue(
                issues,
                "error",
                "visual_tail_gap",
                (
                    f"video track {track.id} ends at {expected_start:.3f}s but timeline "
                    f"ends at {timeline.duration_sec:.3f}s"
                ),
                track=track.id,
            )


def _check_voiceover_overlaps(timeline: EditTimeline, issues: list[TimelineQAIssue]) -> None:
    for track in timeline.audio_tracks:
        if track.role != "voiceover":
            continue
        clips = sorted(
            [clip for clip in track.clips if clip.kind == "voiceover"],
            key=lambda clip: (clip.start_sec, clip.end_sec, clip.id),
        )
        previous: TimelineClip | None = None
        for clip in clips:
            if previous is not None and clip.start_sec < previous.end_sec - TIMELINE_TOLERANCE_SEC:
                _issue(
                    issues,
                    "error",
                    "voiceover_overlap",
                    (
                        f"voiceover overlap on {track.id}: {previous.id} ends at "
                        f"{previous.end_sec:.3f}s and {clip.id} starts at {clip.start_sec:.3f}s"
                    ),
                    clip=clip,
                )
            previous = clip


def _check_transitions(
    transitions: tuple[TimelineTransition, ...],
    clip_ids: set[str],
    issues: list[TimelineQAIssue],
) -> None:
    for transition in transitions:
        if transition.type == "cut" and transition.duration_sec > TIMELINE_TOLERANCE_SEC:
            _issue(
                issues,
                "warning",
                "transition_duration",
                f"cut transition has non-zero duration: {transition.id}",
                track=transition.track,
            )
        if transition.type != "cut" and transition.duration_sec <= TIMELINE_TOLERANCE_SEC:
            _issue(
                issues,
                "error",
                "transition_duration",
                f"{transition.type} transition has no duration: {transition.id}",
                track=transition.track,
            )
        if transition.from_clip_id is not None and transition.from_clip_id not in clip_ids:
            _issue(
                issues,
                "error",
                "transition_reference",
                (
                    f"transition {transition.id} references missing from_clip_id "
                    f"{transition.from_clip_id}"
                ),
                clip_id=transition.from_clip_id,
                track=transition.track,
            )
        if transition.to_clip_id is not None and transition.to_clip_id not in clip_ids:
            _issue(
                issues,
                "error",
                "transition_reference",
                (
                    f"transition {transition.id} references missing to_clip_id "
                    f"{transition.to_clip_id}"
                ),
                clip_id=transition.to_clip_id,
                track=transition.track,
            )


def _check_markers(timeline: EditTimeline, issues: list[TimelineQAIssue]) -> None:
    previous_start = -1.0
    seen_ids: set[str] = set()
    for marker in timeline.markers:
        if marker.id in seen_ids:
            _issue(
                issues,
                "warning",
                "marker_id",
                f"duplicate marker id: {marker.id}",
                scene_id=marker.scene_id,
            )
        seen_ids.add(marker.id)
        if marker.start_sec < previous_start - TIMELINE_TOLERANCE_SEC:
            _issue(
                issues,
                "warning",
                "marker_order",
                f"marker is out of order: {marker.id}",
                scene_id=marker.scene_id,
            )
        previous_start = max(previous_start, marker.start_sec)


def _issue(
    issues: list[TimelineQAIssue],
    level: str,
    check: str,
    message: str,
    *,
    clip: TimelineClip | None = None,
    clip_id: str | None = None,
    scene_id: str | None = None,
    track: str | None = None,
) -> None:
    issues.append(
        TimelineQAIssue(
            level=level,
            check=check,
            message=message,
            clip_id=clip.id if clip is not None else clip_id,
            scene_id=clip.scene_id if clip is not None else scene_id,
            track=clip.track if clip is not None else track,
        )
    )
