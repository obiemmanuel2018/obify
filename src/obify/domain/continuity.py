"""Character continuity contracts shared by planning and generation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


ContinuityLock = Literal["none", "soft", "high"]


@dataclass(frozen=True)
class CharacterProfile:
    """A production-approved identity that may appear in generated visuals."""

    character_id: str
    lock: ContinuityLock = "soft"
    reference_images: tuple[str, ...] = ()
    reference_set_id: str | None = None
    description: str | None = None
    traits: tuple[str, ...] = ()
    wardrobe: str | None = None
    age: str | None = None
    setting: str | None = None
    approved: bool = False
    source: str = "inferred"
    reference_count: int = 1
    reference_styles: tuple[str, ...] = ()


@dataclass(frozen=True)
class CharacterRegistry:
    """Approved character identities available to one production."""

    characters: tuple[CharacterProfile, ...] = ()

    def get(self, character_id: str) -> CharacterProfile | None:
        return next((item for item in self.characters if item.character_id == character_id), None)


@dataclass(frozen=True)
class ContinuityBinding:
    """Reference material and lock level bound to one generated asset request."""

    request_id: str
    character_ids: tuple[str, ...]
    lock: ContinuityLock
    reference_images: tuple[str, ...] = ()
    reference_set_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class ContinuityPlan:
    """Auditable proof of how character identity was protected for an episode."""

    characters: tuple[CharacterProfile, ...] = ()
    bindings: tuple[ContinuityBinding, ...] = ()
    metadata: dict[str, object] = field(default_factory=dict)
