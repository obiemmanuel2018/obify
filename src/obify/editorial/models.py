from __future__ import annotations

from dataclasses import dataclass
from dataclasses import asdict, field
from typing import Any


@dataclass(frozen=True)
class ContentProfile:
    id: str
    research_policy: str
    editorial_contract: str
    verification_policy: str
    presentation_catalog: str
    media_policy: str
    audio_policy: str
    character_policy: str


@dataclass(frozen=True)
class FormatProfile:
    id: str
    structure: tuple[str, ...]


@dataclass(frozen=True)
class EditorialVerificationIssue:
    code: str
    message: str
    level: str = "error"
    scene_id: str | None = None
    claim_id: str | None = None


@dataclass(frozen=True)
class EditorialVerificationReport:
    version: int
    policy: str
    ok: bool
    issues: tuple[EditorialVerificationIssue, ...] = ()
    checked_scene_ids: tuple[str, ...] = ()
    checked_claim_ids: tuple[str, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def errors(self) -> tuple[EditorialVerificationIssue, ...]:
        return tuple(item for item in self.issues if item.level == "error")

    @property
    def warnings(self) -> tuple[EditorialVerificationIssue, ...]:
        return tuple(item for item in self.issues if item.level == "warning")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
