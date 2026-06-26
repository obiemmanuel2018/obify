from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


CopyRole = Literal["title", "lower_third", "caption", "quote", "chapter", "timeline", "date", "cta", "generic"]


@dataclass(frozen=True)
class CopyItem:
    """Slot-safe on-screen text for one scene/template slot."""

    copy_id: str
    scene_id: str
    slot_id: str
    text: str
    role: CopyRole = "generic"
    max_chars: int | None = None
    source: str = "deterministic"
    confidence: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class CopyPlan:
    """Typography and template text decisions before template assignment."""

    items: tuple[CopyItem, ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
