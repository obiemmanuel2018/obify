from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


OpportunityPreviewStatus = Literal["ready", "needs_review"]


@dataclass(frozen=True)
class OpportunityThumbnailPreview:
    """One pre-selection thumbnail direction, not a generated asset."""

    overlay_text: str
    visual_direction: str
    title_pairing: str

    def __post_init__(self) -> None:
        word_count = len(self.overlay_text.split())
        if not 1 <= word_count <= 5:
            raise ValueError("preview thumbnail overlays must contain 1 to 5 words")
        if not self.visual_direction or not self.title_pairing:
            raise ValueError("preview thumbnail directions and title pairings are required")


@dataclass(frozen=True)
class OpportunityPreview:
    """Creator-facing comparison brief for one unselected opportunity."""

    preview_id: str
    opportunity_id: str
    topic: str
    rank: int
    channel_fit: str
    target_viewer: str
    viewer_tension: str
    viewer_promise: str
    click_trigger: str
    title_directions: tuple[str, ...]
    thumbnail_concepts: tuple[OpportunityThumbnailPreview, ...]
    opening_hook: str
    retention_path: tuple[str, ...]
    differentiation: str
    evidence_requirements: tuple[str, ...]
    creative_risks: tuple[str, ...]
    unknowns: tuple[str, ...]
    selection_case: str
    selection_risk: str
    source_record_ids: tuple[str, ...]
    source_urls: tuple[str, ...]
    coverage_classification: str
    coverage_reference_id: str | None
    coverage_differentiation_terms: tuple[str, ...]
    confidence: float | None
    status: OpportunityPreviewStatus = "ready"
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.rank < 1:
            raise ValueError("opportunity preview ranks must be positive")
        if len(self.title_directions) != 3:
            raise ValueError("opportunity previews require exactly three title directions")
        if len(self.thumbnail_concepts) != 2:
            raise ValueError("opportunity previews require exactly two thumbnail concepts")
        if not 3 <= len(self.retention_path) <= 5:
            raise ValueError("opportunity preview retention paths require 3 to 5 beats")
        if len(self.evidence_requirements) < 2:
            raise ValueError("opportunity previews require at least two evidence requirements")
        if not self.source_record_ids:
            raise ValueError("market opportunity previews require source records")
        if len(self.source_record_ids) != len(self.source_urls):
            raise ValueError("opportunity preview source IDs and URLs must align")
        if self.confidence is not None and not 0 <= self.confidence <= 1:
            raise ValueError("opportunity preview confidence must be between 0 and 1")


@dataclass(frozen=True)
class OpportunityPreviewSet:
    """Versioned side-by-side previews that never alter creator selection."""

    channel_id: str
    queue_document_version: int
    evidence_map_id: str
    scan_id: str
    previews: tuple[OpportunityPreview, ...]
    generated_at: str
    analysis_version: str
    queue_input_fingerprint: str = ""
    agent_trace: dict[str, Any] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()
    creator_selection_required: bool = True
    selected_opportunity_id: str | None = None
    schema_version: int = 1
    document_version: int = 1

    def __post_init__(self) -> None:
        if self.queue_document_version < 1 or self.document_version < 1:
            raise ValueError("opportunity preview versions must be positive")
        if not self.previews:
            raise ValueError("opportunity preview sets cannot be empty")
        opportunity_ids = tuple(item.opportunity_id for item in self.previews)
        if len(set(opportunity_ids)) != len(opportunity_ids):
            raise ValueError("opportunity preview sets cannot repeat opportunities")
        if not self.creator_selection_required:
            raise ValueError("opportunity previews cannot bypass explicit creator selection")
