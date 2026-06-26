from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


ReviewSeverity = Literal["info", "warning", "error"]
ReviewCategory = Literal["editorial", "timing", "visual", "audio", "template", "render", "publishability"]


@dataclass(frozen=True)
class ReviewFinding:
    """One publishability or quality finding."""

    severity: ReviewSeverity
    message: str
    category: ReviewCategory = "publishability"
    scene_id: str | None = None
    artifact_id: str | None = None
    fix_hint: str | None = None


@dataclass(frozen=True)
class ReviewReport:
    """Final quality gate result."""

    passed: bool
    findings: tuple[ReviewFinding, ...] = ()
    summary: str | None = None
    metadata: dict[str, str] = field(default_factory=dict)
