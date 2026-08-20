from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


ThumbnailVisualStrategy = Literal[
    "reaction_evidence",
    "contradiction",
    "mechanism",
    "object",
    "transformation",
    "unanswered_evidence",
]
ThumbnailGraphicDevice = Literal[
    "auto",
    "none",
    "arrow",
    "circle",
    "underline",
    "highlight",
    "divider",
]
ThumbnailTextSafeZone = Literal["left", "right", "top", "bottom", "none"]


@dataclass(frozen=True)
class ThumbnailArtDirection:
    """Inspectable visual design contract for one YouTube thumbnail."""

    visual_strategy: ThumbnailVisualStrategy
    primary_subject: str
    emotional_read: str
    supporting_proof: str | None = None
    composition: str = ""
    text_safe_zone: ThumbnailTextSafeZone = "left"
    graphic_device: ThumbnailGraphicDevice = "auto"
    evidence_anchor: str = ""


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
    art_direction: ThumbnailArtDirection | None = None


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
class PackagingCandidate:
    """One inseparable public title and thumbnail promise."""

    candidate_id: str
    title: str
    thumbnail: ThumbnailConcept
    viewer_promise: str = ""
    click_trigger: str = ""
    claim_support: str = ""
    title_thumbnail_relationship: str = ""
    title_message: str = ""
    thumbnail_message: str = ""
    click_question: str = ""
    personal_stakes: str = ""
    angle: str | None = None
    score: float | None = None
    score_breakdown: dict[str, float] = field(default_factory=dict)
    findings: tuple[str, ...] = ()
    status: str = "ideated"
    rendered_path: str | None = None
    selected: bool = False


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
    packaging_candidates: tuple[PackagingCandidate, ...] = ()
    upload_checklist: tuple[UploadChecklistItem, ...] = ()
    final_video_path: str | None = None
    selected_thumbnail_path: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
