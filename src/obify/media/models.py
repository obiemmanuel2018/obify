from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class MediaApproval:
    candidate_id: str
    decision: str
    rights_status: str
    local_path: str | None = None
    available: bool | None = None
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    attribution: str | None = None
    notes: str | None = None


@dataclass(frozen=True)
class ResolvedMediaCandidate:
    id: str
    kind: str
    url: str
    source_id: str | None
    caption: str | None
    decision: str
    rights_status: str
    local_path: str | None
    available: bool | None
    production_ready: bool
    reviewed_by: str | None = None
    reviewed_at: str | None = None
    attribution: str | None = None
    notes: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class MediaResolutionReport:
    version: int = 1
    candidates: tuple[ResolvedMediaCandidate, ...] = ()
    warnings: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def production_assets(self) -> tuple[ResolvedMediaCandidate, ...]:
        return tuple(item for item in self.candidates if item.production_ready)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["ok"] = self.ok
        payload["production_assets"] = [asdict(item) for item in self.production_assets]
        return payload
