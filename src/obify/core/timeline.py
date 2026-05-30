from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal


TimelineTrackType = Literal["video", "audio"]
TimelineClipKind = Literal[
    "video",
    "voiceover",
    "music",
    "sfx",
    "ambience",
    "hold",
    "silence",
]
TimelineTransitionType = Literal[
    "cut",
    "dissolve",
    "fade",
    "wipe_left",
    "wipe_right",
    "slide_left",
    "slide_right",
]
TimelineTimingSource = Literal[
    "manifest",
    "measured_voiceover",
    "voiceover_alignment",
    "measured_visual_clip",
    "generated",
    "inferred",
    "manual",
]


class EditTimelineError(ValueError):
    pass


@dataclass(frozen=True)
class TimelineClip:
    """A clip placement on the final edit timeline.

    This is intentionally renderer-independent. FFmpeg, Resolve, or a future
    renderer should be able to consume the same timing decision.
    """

    id: str
    kind: TimelineClipKind
    track_type: TimelineTrackType
    track: str
    start_sec: float
    end_sec: float
    scene_id: str | None = None
    source_path: Path | None = None
    source_start_sec: float = 0.0
    role: str | None = None
    timing_source: TimelineTimingSource | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.id, "clip id")
        _require_text(self.track, "clip track")
        _require_nonnegative(self.start_sec, "clip start_sec")
        _require_positive(self.end_sec - self.start_sec, "clip duration")
        _require_nonnegative(self.source_start_sec, "clip source_start_sec")
        if self.track_type == "video" and self.kind not in {"video", "hold"}:
            raise EditTimelineError(
                f"video tracks may only contain video or hold clips, got {self.kind!r}"
            )
        if self.track_type == "audio" and self.kind in {"video", "hold"}:
            raise EditTimelineError(
                f"audio tracks may not contain {self.kind!r} clips"
            )
        if self.kind not in {"hold", "silence"} and self.source_path is None:
            raise EditTimelineError(
                f"{self.kind!r} clip {self.id!r} requires source_path"
            )

    @property
    def duration_sec(self) -> float:
        return round(self.end_sec - self.start_sec, 6)

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(_jsonable(asdict(self)))


@dataclass(frozen=True)
class TimelineTrack:
    id: str
    type: TimelineTrackType
    clips: tuple[TimelineClip, ...] = ()
    role: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.id, "track id")
        for clip in self.clips:
            if clip.track_type != self.type:
                raise EditTimelineError(
                    f"track {self.id!r} is {self.type!r} but clip {clip.id!r} is "
                    f"{clip.track_type!r}"
                )
            if clip.track != self.id:
                raise EditTimelineError(
                    f"track {self.id!r} contains clip {clip.id!r} assigned to "
                    f"{clip.track!r}"
                )

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(_jsonable(asdict(self)))


@dataclass(frozen=True)
class TimelineTransition:
    id: str
    type: TimelineTransitionType
    start_sec: float
    duration_sec: float
    from_clip_id: str | None = None
    to_clip_id: str | None = None
    scene_id: str | None = None
    track: str = "video_main"
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.id, "transition id")
        _require_text(self.track, "transition track")
        _require_nonnegative(self.start_sec, "transition start_sec")
        _require_nonnegative(self.duration_sec, "transition duration_sec")

    @property
    def end_sec(self) -> float:
        return round(self.start_sec + self.duration_sec, 6)

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(_jsonable(asdict(self)))


@dataclass(frozen=True)
class TimelineMarker:
    id: str
    start_sec: float
    label: str
    scene_id: str | None = None
    kind: str = "scene"
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.id, "marker id")
        _require_text(self.label, "marker label")
        _require_nonnegative(self.start_sec, "marker start_sec")

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(_jsonable(asdict(self)))


@dataclass(frozen=True)
class EditTimeline:
    """The renderer-independent edit contract for a finished video."""

    title: str
    slug: str
    duration_sec: float
    video_tracks: tuple[TimelineTrack, ...] = ()
    audio_tracks: tuple[TimelineTrack, ...] = ()
    transitions: tuple[TimelineTransition, ...] = ()
    markers: tuple[TimelineMarker, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.title, "timeline title")
        _require_text(self.slug, "timeline slug")
        _require_positive(self.duration_sec, "timeline duration_sec")
        track_ids: set[str] = set()
        for track in (*self.video_tracks, *self.audio_tracks):
            if track.id in track_ids:
                raise EditTimelineError(f"duplicate timeline track id: {track.id!r}")
            track_ids.add(track.id)
            expected_type = "video" if track in self.video_tracks else "audio"
            if track.type != expected_type:
                raise EditTimelineError(
                    f"{expected_type} track collection contains {track.type!r} track "
                    f"{track.id!r}"
                )
            for clip in track.clips:
                if clip.end_sec > self.duration_sec:
                    raise EditTimelineError(
                        f"clip {clip.id!r} ends after timeline duration "
                        f"({clip.end_sec:g}s > {self.duration_sec:g}s)"
                    )
        for transition in self.transitions:
            if transition.end_sec > self.duration_sec:
                raise EditTimelineError(
                    f"transition {transition.id!r} ends after timeline duration "
                    f"({transition.end_sec:g}s > {self.duration_sec:g}s)"
                )
            if transition.track not in track_ids:
                raise EditTimelineError(
                    f"transition {transition.id!r} references unknown track "
                    f"{transition.track!r}"
                )
        for marker in self.markers:
            if marker.start_sec > self.duration_sec:
                raise EditTimelineError(
                    f"marker {marker.id!r} starts after timeline duration "
                    f"({marker.start_sec:g}s > {self.duration_sec:g}s)"
                )

    def clips(self) -> tuple[TimelineClip, ...]:
        return tuple(
            clip
            for track in (*self.video_tracks, *self.audio_tracks)
            for clip in track.clips
        )

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(_jsonable(asdict(self)))


def _require_text(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise EditTimelineError(f"{field_name} must be a non-empty string")


def _require_nonnegative(value: float, field_name: str) -> None:
    if value < 0:
        raise EditTimelineError(f"{field_name} must be >= 0")


def _require_positive(value: float, field_name: str) -> None:
    if value <= 0:
        raise EditTimelineError(f"{field_name} must be > 0")


def _jsonable(value: Any) -> Any:
    if isinstance(value, Path):
        return value.as_posix()
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, tuple):
        return [_jsonable(item) for item in value]
    return value


def _drop_none(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _drop_none(item) for key, item in value.items() if item is not None}
    if isinstance(value, list):
        return [_drop_none(item) for item in value if item is not None]
    return value
