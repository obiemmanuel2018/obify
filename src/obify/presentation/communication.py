from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

from obify.presentation.models import PresentationError


CommunicationJobType = Literal[
    "headline",
    "source_citation",
    "verified_claim",
    "timeline_step",
    "cause_effect",
    "comparison",
    "market_metric",
    "chart",
    "map_location",
    "quote",
    "definition",
    "product_feature",
    "risk_warning",
    "watch_next",
    "scene_reset",
    "emotional_pause",
]
CommunicationJobPriority = Literal["primary", "secondary", "supporting", "background"]

COMMUNICATION_JOB_TYPES: set[str] = {
    "headline",
    "source_citation",
    "verified_claim",
    "timeline_step",
    "cause_effect",
    "comparison",
    "market_metric",
    "chart",
    "map_location",
    "quote",
    "definition",
    "product_feature",
    "risk_warning",
    "watch_next",
    "scene_reset",
    "emotional_pause",
}
COMMUNICATION_JOB_PRIORITIES: set[str] = {
    "primary",
    "secondary",
    "supporting",
    "background",
}


@dataclass(frozen=True)
class CommunicationJob:
    """Renderer-agnostic description of what one beat must communicate."""

    id: str
    type: CommunicationJobType
    priority: CommunicationJobPriority = "secondary"
    text: str | None = None
    anchor: str | None = None
    claim_ids: tuple[str, ...] = ()
    source_ids: tuple[str, ...] = ()
    quote_ids: tuple[str, ...] = ()
    props: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.id, "communication job id")
        _require_member(self.type, COMMUNICATION_JOB_TYPES, "communication job type")
        _require_member(
            self.priority,
            COMMUNICATION_JOB_PRIORITIES,
            "communication job priority",
        )
        _require_optional_text(self.text, "communication job text")
        _require_optional_text(self.anchor, "communication job anchor")
        _require_text_tuple(self.claim_ids, "communication job claim_ids")
        _require_text_tuple(self.source_ids, "communication job source_ids")
        _require_text_tuple(self.quote_ids, "communication job quote_ids")
        if self.type == "verified_claim" and not self.claim_ids:
            raise PresentationError("verified_claim communication jobs require claim_ids")
        if self.type == "source_citation" and not self.source_ids:
            raise PresentationError("source_citation communication jobs require source_ids")
        if self.type == "quote" and not self.quote_ids:
            raise PresentationError("quote communication jobs require quote_ids")

    def to_dict(self) -> dict[str, Any]:
        data = _drop_none(_jsonable(asdict(self)))
        for key in ("claim_ids", "source_ids", "quote_ids"):
            if not data.get(key):
                data.pop(key, None)
        if not self.props:
            data.pop("props", None)
        if not self.metadata:
            data.pop("metadata", None)
        return data


@dataclass(frozen=True)
class SceneCommunicationIntent:
    """Communication jobs attached to one scene before presentation planning."""

    scene_id: str
    purpose: str | None = None
    jobs: tuple[CommunicationJob, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_text(self.scene_id, "scene communication intent scene_id")
        _require_optional_text(self.purpose, "scene communication intent purpose")
        _require_unique_job_ids(self.jobs, f"scene {self.scene_id!r}")

    def to_dict(self) -> dict[str, Any]:
        data = {
            "scene_id": self.scene_id,
            "purpose": self.purpose,
            "jobs": [job.to_dict() for job in self.jobs],
            "metadata": _jsonable(self.metadata),
        }
        if not self.jobs:
            data.pop("jobs")
        if not self.metadata:
            data.pop("metadata")
        return _drop_none(data)


@dataclass(frozen=True)
class CommunicationIntentPlan:
    """Episode-level semantic communication plan before layout decisions."""

    version: int
    content_mode: str
    format_profile: str
    scenes: tuple[SceneCommunicationIntent, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        _require_positive_int(self.version, "communication intent plan version")
        _require_text(self.content_mode, "communication intent plan content_mode")
        _require_text(self.format_profile, "communication intent plan format_profile")
        _require_unique_scene_ids(self.scenes, "communication intent plan")
        _require_unique_job_ids(self.jobs(), "communication intent plan")

    def jobs(self) -> tuple[CommunicationJob, ...]:
        return tuple(job for scene in self.scenes for job in scene.jobs)

    def to_dict(self) -> dict[str, Any]:
        data = {
            "version": self.version,
            "content_mode": self.content_mode,
            "format_profile": self.format_profile,
            "scenes": [scene.to_dict() for scene in self.scenes],
            "metadata": _jsonable(self.metadata),
        }
        if not self.metadata:
            data.pop("metadata")
        return data


def _require_text(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise PresentationError(f"{field_name} must be a non-empty string")


def _require_optional_text(value: str | None, field_name: str) -> None:
    if value is None:
        return
    _require_text(value, field_name)


def _require_positive_int(value: int, field_name: str) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise PresentationError(f"{field_name} must be a positive integer")


def _require_member(value: str, allowed: set[str], field_name: str) -> None:
    if not isinstance(value, str) or value not in allowed:
        raise PresentationError(f"unsupported {field_name}: {value!r}")


def _require_text_tuple(values: tuple[str, ...], field_name: str) -> None:
    if not isinstance(values, tuple):
        raise PresentationError(f"{field_name} must be a tuple of strings")
    for value in values:
        _require_text(value, field_name)


def _require_unique_scene_ids(
    scenes: tuple[SceneCommunicationIntent, ...],
    contract: str,
) -> None:
    seen: set[str] = set()
    for scene in scenes:
        if scene.scene_id in seen:
            raise PresentationError(
                f"duplicate {contract} scene assignment: {scene.scene_id!r}"
            )
        seen.add(scene.scene_id)


def _require_unique_job_ids(jobs: tuple[CommunicationJob, ...], contract: str) -> None:
    seen: set[str] = set()
    for job in jobs:
        if job.id in seen:
            raise PresentationError(
                f"duplicate {contract} communication job: {job.id!r}"
            )
        seen.add(job.id)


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
