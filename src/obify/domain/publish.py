from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class PublishChapter:
    """One YouTube chapter marker."""

    start_sec: float
    label: str


@dataclass(frozen=True)
class ThumbnailConcept:
    """Copy-ready thumbnail direction before image generation exists."""

    concept_id: str
    overlay_text: str
    visual_direction: str
    source_hint: str | None = None
    rationale: str | None = None


@dataclass(frozen=True)
class ThumbnailCandidate:
    """One generated thumbnail file."""

    candidate_id: str
    path: str
    width: int
    height: int
    selected: bool = False
    concept_id: str | None = None


@dataclass(frozen=True)
class UploadChecklistItem:
    """One human upload checklist item."""

    item: str
    passed: bool
    detail: str | None = None


@dataclass(frozen=True)
class PublishPackage:
    """Upload copy and publishing handoff for one completed episode."""

    episode_id: str
    title: str
    alternate_titles: tuple[str, ...] = ()
    description: str = ""
    chapters: tuple[PublishChapter, ...] = ()
    hashtags: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    pinned_comment: str = ""
    thumbnail_concepts: tuple[ThumbnailConcept, ...] = ()
    thumbnail_candidates: tuple[ThumbnailCandidate, ...] = ()
    upload_checklist: tuple[UploadChecklistItem, ...] = ()
    final_video_path: str | None = None
    selected_thumbnail_path: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
