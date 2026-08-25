from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


AssetKind = Literal["voiceover", "image", "video", "music", "sfx", "subtitle", "data"]
AssetStatus = Literal["requested", "generated", "selected", "failed"]
AssetPurpose = Literal["shot", "character_reference"]
AssetReferenceRole = Literal["character_identity", "previous_frame", "style"]
VisualQualityStatus = Literal["approved", "retry", "blocked", "needs_human_review"]


@dataclass(frozen=True)
class VisualQualityFinding:
    """One actionable quality observation for a generated visual candidate."""

    check: str
    status: Literal["passed", "failed", "warning", "unavailable"]
    message: str
    score: float | None = None


@dataclass(frozen=True)
class VisualQualityReport:
    """Persisted acceptance decision for one visual-generation attempt."""

    status: VisualQualityStatus
    request_id: str
    attempt: int
    candidate_path: str
    findings: tuple[VisualQualityFinding, ...] = ()
    scores: dict[str, float] = field(default_factory=dict)
    retry_prompt: str | None = None
    reviewer_trace: dict[str, Any] = field(default_factory=dict)

    def to_metadata(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "request_id": self.request_id,
            "attempt": self.attempt,
            "candidate_path": self.candidate_path,
            "findings": tuple(
                {
                    "check": finding.check,
                    "status": finding.status,
                    "message": finding.message,
                    "score": finding.score,
                }
                for finding in self.findings
            ),
            "scores": self.scores,
            "retry_prompt": self.retry_prompt,
            "reviewer_trace": self.reviewer_trace,
        }


@dataclass(frozen=True)
class AssetReference:
    """A local image input with an explicit production role.

    ``reference_images`` remains on :class:`AssetRequest` for compatibility with
    persisted plans and external callers.  New image code should use this typed
    form so a provider can preserve identity before optional continuity inputs.
    """

    path: str
    role: AssetReferenceRole
    character_id: str | None = None


@dataclass(frozen=True)
class AssetRequest:
    """Intent for an asset that should be generated or selected."""

    request_id: str
    kind: AssetKind
    scene_id: str | None = None
    prompt: str | None = None
    duration_sec: float | None = None
    beat_id: str | None = None
    script_segment_id: str | None = None
    style_tags: tuple[str, ...] = ()
    required: bool = True
    purpose: AssetPurpose = "shot"
    character_ids: tuple[str, ...] = ()
    reference_images: tuple[str, ...] = ()
    references: tuple[AssetReference, ...] = ()
    depends_on_request_ids: tuple[str, ...] = ()
    output_path: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AssetRef:
    """Resolved media or data artifact that can be consumed by renderers."""

    asset_id: str
    kind: AssetKind
    path: str
    scene_id: str | None = None
    beat_id: str | None = None
    status: AssetStatus = "generated"
    duration_sec: float | None = None
    width: int | None = None
    height: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AssetPlan:
    """Resolved asset paths and metadata for the production timeline."""

    requests: tuple[AssetRequest, ...] = ()
    assets: tuple[AssetRef, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
