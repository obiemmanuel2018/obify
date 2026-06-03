from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal


PresentationIntensity = Literal["restrained", "low", "medium", "high"]
PresentationEventPlacement = Literal[
    "lower_left",
    "lower_right",
    "center_low",
    "right_rail",
    "top_right",
    "bottom_strip",
]
PresentationEventWeight = Literal["subtle", "normal", "strong", "climax"]
PresentationEventTriggerKind = Literal[
    "phrase",
    "scene_start",
    "manual",
    "sentence",
    "word_range",
    "clip_start",
]
MAX_EVENT_ANCHOR_WORDS = 8
_ANCHOR_DISALLOWED_CHARS = {".", "?", "!", "…", '"', "“", "”", "‘", "’"}
EVENT_VARIANTS = {
    "whisper",
    "revelation",
    "scripture",
    "interrogation",
    "mourning",
    "evidence",
    "record",
    "identity",
    "detail",
    "chapter",
}
EVENT_PLACEMENTS = {
    "lower_left",
    "lower_right",
    "center_low",
    "right_rail",
    "top_right",
    "bottom_strip",
}
EVENT_WEIGHTS = {"subtle", "normal", "strong", "climax"}


class PresentationError(ValueError):
    pass


@dataclass(frozen=True)
class EpisodeTreatment:
    """Semantic episode-level direction before a renderer resolves components."""

    template_family: str
    style_pack: str
    mood: str | None = None
    visual_rhythm: str | None = None
    motif: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.template_family, "treatment template_family")
        _require_text(self.style_pack, "treatment style_pack")

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(_jsonable(asdict(self)))


@dataclass(frozen=True)
class ScenePresentationEventIntent:
    """Voiceover-anchored presentation component authored inside one scene."""

    id: str
    component: str
    anchor: str
    variant: str | None = None
    placement: PresentationEventPlacement | None = None
    weight: PresentationEventWeight | None = None
    duration_sec: float | None = None
    props: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.id, "scene presentation event id")
        _require_text(self.component, "scene presentation event component")
        _require_text(self.anchor, "scene presentation event anchor")
        _require_voiceover_anchor(self.anchor, "scene presentation event anchor")
        _require_optional_member(self.variant, EVENT_VARIANTS, "scene presentation event variant")
        _require_optional_member(
            self.placement,
            EVENT_PLACEMENTS,
            "scene presentation event placement",
        )
        _require_optional_member(self.weight, EVENT_WEIGHTS, "scene presentation event weight")
        if self.duration_sec is not None:
            _require_positive_number(
                self.duration_sec,
                "scene presentation event duration_sec",
            )

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(_jsonable(asdict(self)))


@dataclass(frozen=True)
class ScenePresentationIntent:
    """Renderer-independent design intent for one production scene."""

    scene_id: str
    pattern: str | None = None
    implementation: str | None = None
    intensity: PresentationIntensity = "medium"
    purpose: str | None = None
    props: dict[str, Any] = field(default_factory=dict)
    events: tuple[ScenePresentationEventIntent, ...] = ()

    def __post_init__(self) -> None:
        _require_text(self.scene_id, "scene presentation intent scene_id")
        if self.pattern is not None:
            _require_text(self.pattern, "scene presentation intent pattern")
        if self.implementation is not None:
            _require_text(self.implementation, "scene presentation intent implementation")
        _require_intensity(self.intensity)
        _require_unique_event_ids(self.events, f"scene {self.scene_id!r}")

    def to_dict(self) -> dict[str, Any]:
        data = _drop_none(_jsonable(asdict(self)))
        if not self.events:
            data.pop("events", None)
        return data


@dataclass(frozen=True)
class PresentationIntent:
    """Bounded semantic input for deterministic presentation compilation."""

    version: int
    treatment: EpisodeTreatment
    scenes: tuple[ScenePresentationIntent, ...] = ()
    events: tuple[PresentationEventIntent, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_positive_int(self.version, "presentation intent version")
        _require_unique_scene_ids(self.scenes, "presentation intent")
        _require_unique_event_ids(self.event_intents(), "presentation intent")

    def to_dict(self) -> dict[str, Any]:
        data = {
            "version": self.version,
            "treatment": self.treatment.to_dict(),
            "scenes": [scene.to_dict() for scene in self.scenes],
            "metadata": _jsonable(self.metadata),
        }
        if self.events:
            data["events"] = [event.to_dict() for event in self.events]
        return _drop_none(data)

    def event_intents(self) -> tuple[PresentationEventIntent, ...]:
        nested: list[PresentationEventIntent] = []
        for scene in self.scenes:
            for event in scene.events:
                nested.append(
                    PresentationEventIntent(
                        id=event.id,
                        scene_id=scene.scene_id,
                        component=event.component,
                        trigger=PresentationEventTrigger(
                            kind="phrase",
                            phrase=event.anchor,
                        ),
                        variant=event.variant,
                        placement=event.placement,
                        weight=event.weight,
                        duration_sec=event.duration_sec,
                        props=event.props,
                        metadata={
                            **event.metadata,
                            "anchor": event.anchor,
                            "source": "scene.events",
                        },
                    )
                )
        return (*self.events, *nested)


@dataclass(frozen=True)
class ResolvedScenePresentation:
    """Validated pattern selection ready for renderer-specific translation."""

    scene_id: str
    pattern: str
    variant: str
    implementation: str = "custom"
    intensity: PresentationIntensity = "medium"
    props: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.scene_id, "resolved scene presentation scene_id")
        _require_text(self.pattern, "resolved scene presentation pattern")
        _require_text(self.implementation, "resolved scene presentation implementation")
        _require_text(self.variant, "resolved scene presentation variant")
        _require_intensity(self.intensity)

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(_jsonable(asdict(self)))


@dataclass(frozen=True)
class PresentationEventTrigger:
    """Semantic timing request before voiceover alignment resolves it."""

    kind: PresentationEventTriggerKind
    phrase: str | None = None
    start_sec: float | None = None
    sentence_index: int | None = None
    word_start: int | None = None
    word_end: int | None = None
    clip_id: str | None = None
    clip_index: int | None = None

    def __post_init__(self) -> None:
        if self.kind not in {
            "phrase",
            "scene_start",
            "manual",
            "sentence",
            "word_range",
            "clip_start",
        }:
            raise PresentationError(f"unsupported presentation event trigger: {self.kind!r}")
        if self.kind == "phrase":
            _require_text(self.phrase, "presentation event trigger phrase")
        if self.kind == "manual":
            _require_non_negative_number(self.start_sec, "presentation event trigger start_sec")
        if self.kind == "sentence":
            _require_non_negative_int(
                self.sentence_index,
                "presentation event trigger sentence_index",
            )
        if self.kind == "word_range":
            _require_non_negative_int(self.word_start, "presentation event trigger word_start")
            _require_positive_int(self.word_end, "presentation event trigger word_end")
            if self.word_end <= self.word_start:
                raise PresentationError("presentation event trigger word_end must be after word_start")
        if self.kind == "clip_start" and self.clip_id is None:
            _require_non_negative_int(
                self.clip_index,
                "presentation event trigger clip_index",
            )

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(_jsonable(asdict(self)))


@dataclass(frozen=True)
class PresentationEventIntent:
    """Renderer-independent component request anchored by a semantic trigger."""

    id: str
    scene_id: str
    component: str
    trigger: PresentationEventTrigger
    variant: str | None = None
    placement: PresentationEventPlacement | None = None
    weight: PresentationEventWeight | None = None
    duration_sec: float | None = None
    props: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.id, "presentation event intent id")
        _require_text(self.scene_id, "presentation event intent scene_id")
        _require_text(self.component, "presentation event intent component")
        _require_optional_member(self.variant, EVENT_VARIANTS, "presentation event intent variant")
        _require_optional_member(
            self.placement,
            EVENT_PLACEMENTS,
            "presentation event intent placement",
        )
        _require_optional_member(self.weight, EVENT_WEIGHTS, "presentation event intent weight")
        if self.duration_sec is not None:
            _require_positive_number(
                self.duration_sec,
                "presentation event intent duration_sec",
            )

    def to_dict(self) -> dict[str, Any]:
        return _drop_none(_jsonable(asdict(self)))


@dataclass(frozen=True)
class ResolvedPresentationEvent:
    """Renderer-independent timed presentation component for one scene."""

    id: str
    scene_id: str
    component: str
    from_frame: int
    duration_in_frames: int
    variant: str | None = None
    placement: PresentationEventPlacement | None = None
    weight: PresentationEventWeight | None = None
    props: dict[str, Any] = field(default_factory=dict)
    display: dict[str, Any] = field(default_factory=dict)
    child_timings: tuple[dict[str, Any], ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.id, "resolved presentation event id")
        _require_text(self.scene_id, "resolved presentation event scene_id")
        _require_text(self.component, "resolved presentation event component")
        _require_non_negative_int(self.from_frame, "resolved presentation event from_frame")
        _require_positive_int(
            self.duration_in_frames,
            "resolved presentation event duration_in_frames",
        )
        _require_optional_member(self.variant, EVENT_VARIANTS, "resolved presentation event variant")
        _require_optional_member(
            self.placement,
            EVENT_PLACEMENTS,
            "resolved presentation event placement",
        )
        _require_optional_member(self.weight, EVENT_WEIGHTS, "resolved presentation event weight")

    def to_dict(self) -> dict[str, Any]:
        data = _drop_none(_jsonable(asdict(self)))
        if not self.display:
            data.pop("display", None)
        if not self.child_timings:
            data.pop("child_timings", None)
        return data


@dataclass(frozen=True)
class PresentationPlan:
    """Renderer-independent visual composition contract for one episode."""

    version: int
    template_family: str
    style_pack: str
    seed: str
    scenes: tuple[ResolvedScenePresentation, ...] = ()
    events: tuple[ResolvedPresentationEvent, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_positive_int(self.version, "presentation plan version")
        _require_text(self.template_family, "presentation plan template_family")
        _require_text(self.style_pack, "presentation plan style_pack")
        _require_text(self.seed, "presentation plan seed")
        _require_unique_scene_ids(self.scenes, "presentation plan")
        _require_unique_event_ids(self.events, "presentation plan")

    def to_dict(self) -> dict[str, Any]:
        data = {
            "version": self.version,
            "template_family": self.template_family,
            "style_pack": self.style_pack,
            "seed": self.seed,
            "scenes": [scene.to_dict() for scene in self.scenes],
            "metadata": _jsonable(self.metadata),
        }
        if self.events:
            data["events"] = [event.to_dict() for event in self.events]
        return _drop_none(data)


def _require_text(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise PresentationError(f"{field_name} must be a non-empty string")


def _require_positive_int(value: int, field_name: str) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise PresentationError(f"{field_name} must be a positive integer")


def _require_non_negative_int(value: int, field_name: str) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise PresentationError(f"{field_name} must be a non-negative integer")


def _require_positive_number(value: float | int | None, field_name: str) -> None:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        raise PresentationError(f"{field_name} must be a positive number")


def _require_non_negative_number(value: float | int | None, field_name: str) -> None:
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0:
        raise PresentationError(f"{field_name} must be a non-negative number")


def _require_voiceover_anchor(value: str, field_name: str) -> None:
    words = [word for word in value.strip().split() if word]
    if len(words) > MAX_EVENT_ANCHOR_WORDS:
        raise PresentationError(
            f"{field_name} must be a short voiceover phrase "
            f"({MAX_EVENT_ANCHOR_WORDS} words or fewer)"
        )
    invalid = sorted(char for char in _ANCHOR_DISALLOWED_CHARS if char in value)
    if invalid:
        raise PresentationError(
            f"{field_name} must not contain sentence punctuation or quotation marks: "
            + " ".join(invalid)
        )


def sanitize_voiceover_anchor(value: str) -> str:
    return " ".join(
        "".join(char for char in value if char not in _ANCHOR_DISALLOWED_CHARS).split()
    )


def _require_intensity(value: str) -> None:
    if value not in {"restrained", "low", "medium", "high"}:
        raise PresentationError(f"unsupported presentation intensity: {value!r}")


def _require_optional_member(
    value: str | None,
    allowed: set[str],
    field_name: str,
) -> None:
    if value is None:
        return
    if not isinstance(value, str) or value not in allowed:
        raise PresentationError(f"unsupported {field_name}: {value!r}")


def _require_unique_scene_ids(scenes: tuple[Any, ...], contract: str) -> None:
    seen: set[str] = set()
    for scene in scenes:
        if scene.scene_id in seen:
            raise PresentationError(
                f"duplicate {contract} scene assignment: {scene.scene_id!r}"
            )
        seen.add(scene.scene_id)


def _require_unique_event_ids(events: tuple[Any, ...], contract: str) -> None:
    seen: set[str] = set()
    for event in events:
        if event.id in seen:
            raise PresentationError(
                f"duplicate {contract} event assignment: {event.id!r}"
            )
        seen.add(event.id)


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
        return {
            key: _drop_none(item)
            for key, item in value.items()
            if item is not None
        }
    if isinstance(value, list):
        return [_drop_none(item) for item in value if item is not None]
    return value
