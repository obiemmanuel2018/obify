from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


ApprovalDecision = Literal["approve", "approve_with_notes", "revision_requested"]


@dataclass(frozen=True)
class ApprovalRecord:
    """Human publishing decision after automated review and creative review."""

    decision: ApprovalDecision
    publishable: bool
    reviewer: str | None = None
    note: str | None = None
    final_output_path: str | None = None
    review_report_path: str | None = None
    technical_passed: bool = False
    creative_approved: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)
